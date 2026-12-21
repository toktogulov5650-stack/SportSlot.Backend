from django.contrib.auth.models import User
from django.core.exceptions import ObjectDoesNotExist
from rest_framework import serializers

from .models import AMENITIES, Booking, Favorite, Message, Notification, Profile, Tournament, Venue, VenuePhoto
from .services import next_free, normalize_phone


def role_of(user):
    profile = Profile.objects.filter(user=user).first()
    return profile.role if profile else 'user'


def user_data(user):
    return {
        'id': user.id,
        'name': user.first_name,
        'email': user.email,
        'role': role_of(user),
    }


class RegisterSerializer(serializers.Serializer):

    name = serializers.CharField(min_length=2, max_length=50)
    email = serializers.EmailField()
    password = serializers.CharField(min_length=6, max_length=50)
    role = serializers.ChoiceField(choices=['user', 'owner'])

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError('Этот email уже зарегистрирован')
        return value


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField()


class VenueSerializer(serializers.ModelSerializer):

    is_favorite = serializers.SerializerMethodField()
    next_free = serializers.SerializerMethodField()
    photo_url = serializers.SerializerMethodField()
    amenities = serializers.ListField(
        child=serializers.ChoiceField(choices=AMENITIES), required=False, max_length=len(AMENITIES))

    class Meta:
        model = Venue
        fields = [
            'id', 'sport', 'name', 'address', 'phone', 'price', 'rating', 'surface',
            'capacity', 'open_hour', 'close_hour', 'is_active', 'amenities',
            'is_favorite', 'next_free', 'photo_url',
        ]
        read_only_fields = ['id', 'rating']

    def get_photo_url(self, venue):
        updated = VenuePhoto.objects.filter(venue=venue).values_list('updated_at', flat=True).first()
        if updated is None:
            return None
        return f'/api/venues/{venue.id}/photo/?v={int(updated.timestamp())}'

    def get_is_favorite(self, venue):
        user = self.context['request'].user
        if not user.is_authenticated:
            return False
        return Favorite.objects.filter(user=user, venue=venue).exists()

    def get_next_free(self, venue):
        return next_free(venue)

    def validate(self, data):
        open_hour = data.get('open_hour', getattr(self.instance, 'open_hour', 10))
        close_hour = data.get('close_hour', getattr(self.instance, 'close_hour', 22))
        if close_hour > 24:
            raise serializers.ValidationError('Закрытие не может быть позже 24:00')
        if close_hour <= open_hour:
            raise serializers.ValidationError('Закрытие должно быть позже открытия')
        return data

    def validate_amenities(self, value):
        # без повторов, порядок как в списке удобств
        return [a for a in AMENITIES if a in value]

    def validate_phone(self, value):
        phone = normalize_phone(value)
        if phone is None:
            raise serializers.ValidationError('Введите корректный номер телефона')
        return phone

    def validate_price(self, value):
        if value < 100:
            raise serializers.ValidationError('Цена за час — от 100 сом')
        return value


class BookingSerializer(serializers.ModelSerializer):

    venue_id = serializers.IntegerField(source='venue.id', read_only=True)
    venue_name = serializers.CharField(source='venue.name', read_only=True)
    sport = serializers.CharField(source='venue.sport', read_only=True)
    user_name = serializers.CharField(source='user.first_name', read_only=True)
    user_email = serializers.CharField(source='user.email', read_only=True)
    is_upcoming = serializers.BooleanField(read_only=True)

    class Meta:
        model = Booking
        fields = [
            'id', 'code', 'venue_id', 'venue_name', 'sport', 'date',
            'start_hour', 'hours_count', 'price', 'status', 'cancelled_by',
            'reason', 'is_upcoming', 'user_name', 'user_email', 'created_at',
        ]


class BookingCreateSerializer(serializers.Serializer):

    venue = serializers.IntegerField()
    date = serializers.DateField()
    hours = serializers.ListField(child=serializers.IntegerField(min_value=0, max_value=23))


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ['id', 'title', 'text', 'sport', 'is_read', 'created_at']


class TournamentCreateSerializer(serializers.Serializer):

    venue = serializers.IntegerField()
    title = serializers.CharField(max_length=100)
    description = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')
    date = serializers.DateField()
    start_hour = serializers.IntegerField(min_value=0, max_value=23)
    hours_count = serializers.IntegerField(min_value=1, max_value=24, default=2)
    fee = serializers.IntegerField(min_value=0, max_value=1000000, default=0)
    max_players = serializers.IntegerField(min_value=2, max_value=200, default=10)
    entry_type = serializers.ChoiceField(choices=['solo', 'team'], default='solo')


def tournament_photo_url(tournament):
    try:
        updated = tournament.photo.updated_at
    except ObjectDoesNotExist:
        return None
    return f'/api/tournaments/{tournament.id}/photo/?v={int(updated.timestamp())}'


def tournament_data(tournament, user, with_players=False):
    """Турнир для приложения. players_count и joined считаются по записям."""
    entries = list(tournament.entries.select_related('user'))
    venue = tournament.venue
    data = {
        'id': tournament.id,
        'title': tournament.title,
        'description': tournament.description,
        'sport': venue.sport,
        'venue_id': venue.id,
        'venue_name': venue.name,
        'venue_address': venue.address,
        'venue_phone': venue.phone,
        'date': tournament.date.isoformat(),
        'start_hour': tournament.start_hour,
        'hours_count': tournament.hours_count,
        'fee': tournament.fee,
        'max_players': tournament.max_players,
        'players_count': sum(e.team_size for e in entries),
        'status': tournament.status,
        'entry_type': tournament.entry_type,
        'is_finished': tournament.is_finished,
        'joined': user.is_authenticated and any(e.user_id == user.id for e in entries),
        'photo_url': tournament_photo_url(tournament),
    }
    if with_players and user.is_authenticated:
        data['players'] = [f'{e.team_name} · {e.team_size}' if e.team_name else e.user.first_name for e in entries]
    return data


def conversation_data(conversation, user):
    """Беседа для списка. Для игрока собеседник — площадка, для владельца — игрок."""
    last = conversation.messages.order_by('-id').first()
    unread = conversation.messages.filter(is_read=False).exclude(sender=user).count()
    venue = conversation.venue
    as_owner = venue.owner_id == user.id
    return {
        'id': conversation.id,
        'venue_id': venue.id,
        'venue_name': venue.name,
        'sport': venue.sport,
        'title': conversation.user.first_name if as_owner else venue.name,
        'subtitle': venue.name if as_owner else venue.address,
        'last_text': last.text if last else '',
        'last_at': (last.created_at if last else conversation.last_message_at).isoformat(),
        'last_mine': bool(last and last.sender_id == user.id),
        'unread': unread,
    }


def message_data(message, user):
    return {
        'id': message.id,
        'text': message.text,
        'mine': message.sender_id == user.id,
        'created_at': message.created_at.isoformat(),
    }
