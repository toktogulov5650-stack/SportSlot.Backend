import base64
import binascii

from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from . import services
from django.db.models import Q

from .models import (BlockedSlot, Booking, Conversation, Favorite, Notification, Profile, Tournament, TournamentPhoto,
                     Venue, VenuePhoto)
from .serializers import (
    BookingCreateSerializer, BookingSerializer, LoginSerializer,
    NotificationSerializer, RegisterSerializer, TournamentCreateSerializer, VenueSerializer,
    conversation_data, message_data, role_of, tournament_data, user_data,
)


def error(message, status=400):
    return Response({'error': message}, status=status)


def first_error(errors):
    for value in errors.values():
        if isinstance(value, (list, tuple)) and value:
            return str(value[0])
        return str(value)
    return 'Неверные данные'


def wrong_role():
    return error('Это действие недоступно для вашей роли', 403)


@api_view(['POST'])
@permission_classes([AllowAny])
def register(request):
    serializer = RegisterSerializer(data=request.data)
    if not serializer.is_valid():
        return error(first_error(serializer.errors))
    data = serializer.validated_data

    user = User.objects.create_user(
        username=data['email'],
        email=data['email'],
        password=data['password'],
        first_name=data['name'],
    )
    Profile.objects.create(user=user, role=data['role'])

    text = ('Добавьте площадки и управляйте расписанием' if data['role'] == 'owner'
            else 'Выберите площадку и забронируйте время')
    services.notify(user, 'Добро пожаловать', text)

    token, _ = Token.objects.get_or_create(user=user)
    return Response({'token': token.key, 'user': user_data(user)}, status=201)


@api_view(['POST'])
@permission_classes([AllowAny])
def login(request):
    serializer = LoginSerializer(data=request.data)
    if not serializer.is_valid():
        return error('Введите email и пароль')
    email = serializer.validated_data['email'].strip().lower()

    user = authenticate(username=email, password=serializer.validated_data['password'])
    if user is None:
        return error('Неверный email или пароль')

    token, _ = Token.objects.get_or_create(user=user)
    return Response({'token': token.key, 'user': user_data(user)})


@api_view(['GET'])
def me(request):
    return Response(user_data(request.user))


@api_view(['GET'])
@permission_classes([AllowAny])
def venues_list(request):
    venues = Venue.objects.filter(is_active=True).order_by('id')
    sport = request.query_params.get('sport')
    if sport:
        venues = venues.filter(sport=sport)
    return Response(VenueSerializer(venues, many=True, context={'request': request}).data)


@api_view(['GET'])
@permission_classes([AllowAny])
def venue_slots(request, venue_id):
    venue = get_object_or_404(Venue, id=venue_id)
    is_owner = request.user.is_authenticated and venue.owner_id == request.user.id
    if not venue.is_active and not is_owner:
        return error('Площадка недоступна', 404)

    day = parse_date(request.query_params.get('date', '')) or services.today()
    slots = services.day_slots(venue, day)

    if is_owner:
        bookings = Booking.objects.filter(id__in=[s['booking_id'] for s in slots if 'booking_id' in s])
        names = {b.id: b.user.first_name for b in bookings.select_related('user')}
        for slot in slots:
            if 'booking_id' in slot:
                slot['user_name'] = names.get(slot['booking_id'], '')
    else:
        for slot in slots:
            slot.pop('booking_id', None)

    return Response({'venue_id': venue.id, 'date': day.isoformat(), 'slots': slots})


@api_view(['GET'])
@permission_classes([AllowAny])
def venue_photo(request, venue_id):
    photo = get_object_or_404(VenuePhoto, venue_id=venue_id)
    response = HttpResponse(bytes(photo.data), content_type=photo.content_type)
    response['Cache-Control'] = 'public, max-age=86400'
    return response


@api_view(['GET'])
@permission_classes([AllowAny])
def tournament_photo(request, tournament_id):
    photo = get_object_or_404(TournamentPhoto, tournament_id=tournament_id)
    response = HttpResponse(bytes(photo.data), content_type=photo.content_type)
    response['Cache-Control'] = 'public, max-age=86400'
    return response


@api_view(['POST'])
def favorite_toggle(request, venue_id):
    venue = get_object_or_404(Venue, id=venue_id)
    favorite, created = Favorite.objects.get_or_create(user=request.user, venue=venue)
    if not created:
        favorite.delete()
    return Response({'is_favorite': created})


@api_view(['GET', 'POST'])
def booking_list_create(request):
    role = role_of(request.user)

    if request.method == 'GET':
        if role == 'owner':
            bookings = Booking.objects.filter(venue__owner=request.user)
        else:
            bookings = Booking.objects.filter(user=request.user)
        bookings = bookings.select_related('venue', 'user').order_by('-date', '-start_hour')
        return Response(BookingSerializer(bookings, many=True).data)

    if role != 'user':
        return wrong_role()
    serializer = BookingCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return error(first_error(serializer.errors))
    data = serializer.validated_data

    venue = get_object_or_404(Venue, id=data['venue'])
    try:
        booking = services.create_booking(request.user, venue, data['date'], data['hours'])
    except services.BookingError as e:
        return error(str(e))
    return Response(BookingSerializer(booking).data, status=201)


@api_view(['POST'])
def booking_cancel(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id)
    try:
        if booking.user_id == request.user.id:
            services.cancel_by_player(booking)
        elif booking.venue.owner_id == request.user.id:
            services.cancel_by_owner(booking, request.data.get('reason', ''))
        else:
            return error('Бронь не найдена', 404)
    except services.BookingError as e:
        return error(str(e))
    return Response(BookingSerializer(booking).data)


@api_view(['GET'])
def notifications(request):
    items = Notification.objects.filter(user=request.user)[:50]
    return Response(NotificationSerializer(items, many=True).data)


@api_view(['POST'])
def notifications_read(request):
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    return Response({'ok': True})


@api_view(['GET', 'POST'])
def owner_venues(request):
    if role_of(request.user) != 'owner':
        return wrong_role()

    if request.method == 'GET':
        venues = Venue.objects.filter(owner=request.user).order_by('id')
        return Response(VenueSerializer(venues, many=True, context={'request': request}).data)

    serializer = VenueSerializer(data=request.data, context={'request': request})
    if not serializer.is_valid():
        return error(first_error(serializer.errors))
    venue = serializer.save(owner=request.user)
    return Response(VenueSerializer(venue, context={'request': request}).data, status=201)


@api_view(['GET', 'PUT', 'PATCH', 'DELETE'])
def owner_venue_detail(request, venue_id):
    if role_of(request.user) != 'owner':
        return wrong_role()
    venue = get_object_or_404(Venue, id=venue_id, owner=request.user)

    if request.method == 'DELETE':
        has_future = any(b.is_upcoming for b in venue.bookings.filter(status='active'))
        if has_future:
            return error('Сначала отмените будущие брони')
        if any(t.is_upcoming for t in venue.tournaments.filter(status='open')):
            return error('Сначала отмените будущие турниры')
        venue.delete()
        return Response(status=204)

    if request.method in ('PUT', 'PATCH'):
        serializer = VenueSerializer(venue, data=request.data, partial=True,
                                     context={'request': request})
        if not serializer.is_valid():
            return error(first_error(serializer.errors))
        venue = serializer.save()

    return Response(VenueSerializer(venue, context={'request': request}).data)


@api_view(['GET'])
def owner_stats(request):
    """Статистика для главного экрана владельца (считает services.owner_stats)."""
    if role_of(request.user) != 'owner':
        return wrong_role()
    return Response(services.owner_stats(request.user))


@api_view(['POST', 'DELETE'])
def owner_venue_photo(request, venue_id):
    if role_of(request.user) != 'owner':
        return wrong_role()
    venue = get_object_or_404(Venue, id=venue_id, owner=request.user)

    if request.method == 'DELETE':
        VenuePhoto.objects.filter(venue=venue).delete()
    else:
        try:
            data = base64.b64decode(request.data.get('image', ''), validate=True)
        except (binascii.Error, ValueError, TypeError):
            return error('Не удалось прочитать фото')
        try:
            services.save_photo(venue, data)
        except services.PhotoError as e:
            return error(str(e))
    return Response(VenueSerializer(venue, context={'request': request}).data)


@api_view(['POST'])
def owner_block_slot(request, venue_id):
    if role_of(request.user) != 'owner':
        return wrong_role()
    venue = get_object_or_404(Venue, id=venue_id, owner=request.user)

    day = parse_date(str(request.data.get('date', '')))
    try:
        hour = int(request.data.get('hour'))
    except (TypeError, ValueError):
        return error('Укажите час')
    if day is None or hour not in venue.hours():
        return error('Неверная дата или час')

    blocked = BlockedSlot.objects.filter(venue=venue, date=day, hour=hour).first()
    if blocked:
        if blocked.tournament_id:
            return error('Этот час занят турниром')
        blocked.delete()
        return Response({'blocked': False})

    state = {s['hour']: s['state'] for s in services.day_slots(venue, day)}[hour]
    if state != 'free':
        return error('Этот час нельзя закрыть')
    BlockedSlot.objects.create(venue=venue, date=day, hour=hour)
    return Response({'blocked': True})


# ---------------------------------------------------------------------------
# Турниры

def _tournaments_qs():
    return Tournament.objects.select_related('venue', 'venue__owner', 'photo').prefetch_related('entries__user')


@api_view(['GET'])
@permission_classes([AllowAny])
def tournaments_list(request):
    """Предстоящие турниры на включённых площадках."""
    items = _tournaments_qs().filter(status='open', venue__is_active=True)
    sport = request.query_params.get('sport')
    if sport:
        items = items.filter(venue__sport=sport)
    result = [tournament_data(t, request.user) for t in items if not t.is_finished]
    return Response(result)


@api_view(['GET'])
@permission_classes([AllowAny])
def tournament_detail(request, tournament_id):
    tournament = get_object_or_404(_tournaments_qs(), id=tournament_id)
    is_owner = request.user.is_authenticated and tournament.venue.owner_id == request.user.id
    if not tournament.venue.is_active and not is_owner:
        return error('Турнир не найден', 404)
    return Response(tournament_data(tournament, request.user, with_players=True))


@api_view(['POST'])
def tournament_join(request, tournament_id):
    if role_of(request.user) != 'user':
        return wrong_role()
    tournament = get_object_or_404(Tournament, id=tournament_id, venue__is_active=True)
    try:
        services.join_tournament(request.user, tournament.id, request.data.get('team_name', ''), request.data.get('team_size', 1))
    except services.TournamentError as e:
        return error(str(e))
    tournament = get_object_or_404(_tournaments_qs(), id=tournament_id)
    return Response(tournament_data(tournament, request.user, with_players=True))


@api_view(['POST'])
def tournament_leave(request, tournament_id):
    tournament = get_object_or_404(_tournaments_qs(), id=tournament_id)
    try:
        services.leave_tournament(request.user, tournament)
    except services.TournamentError as e:
        return error(str(e))
    tournament = get_object_or_404(_tournaments_qs(), id=tournament_id)
    return Response(tournament_data(tournament, request.user, with_players=True))


@api_view(['GET', 'POST'])
def owner_tournaments(request):
    if role_of(request.user) != 'owner':
        return wrong_role()

    if request.method == 'GET':
        items = _tournaments_qs().filter(venue__owner=request.user).order_by('-date', '-start_hour')
        return Response([tournament_data(t, request.user) for t in items])

    serializer = TournamentCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return error(first_error(serializer.errors))
    d = serializer.validated_data
    venue = get_object_or_404(Venue, id=d['venue'], owner=request.user)
    try:
        tournament = services.create_tournament(
            venue, d['title'], d['date'], d['start_hour'], d['hours_count'],
            d['fee'], d['max_players'], d['description'], d['entry_type'])
    except services.TournamentError as e:
        return error(str(e))
    tournament = get_object_or_404(_tournaments_qs(), id=tournament.id)
    return Response(tournament_data(tournament, request.user, with_players=True), status=201)


@api_view(['POST', 'DELETE'])
def owner_tournament_photo(request, tournament_id):
    if role_of(request.user) != 'owner':
        return wrong_role()
    tournament = get_object_or_404(_tournaments_qs(), id=tournament_id, venue__owner=request.user)

    if request.method == 'DELETE':
        TournamentPhoto.objects.filter(tournament=tournament).delete()
    else:
        try:
            data = base64.b64decode(request.data.get('image', ''), validate=True)
        except (binascii.Error, ValueError, TypeError):
            return error('Не удалось прочитать фото')
        try:
            services.save_tournament_photo(tournament, data)
        except services.PhotoError as e:
            return error(str(e))
    tournament = get_object_or_404(_tournaments_qs(), id=tournament_id)
    return Response(tournament_data(tournament, request.user, with_players=True))


@api_view(['POST'])
def owner_tournament_cancel(request, tournament_id):
    if role_of(request.user) != 'owner':
        return wrong_role()
    tournament = get_object_or_404(_tournaments_qs(), id=tournament_id, venue__owner=request.user)
    try:
        services.cancel_tournament(tournament)
    except services.TournamentError as e:
        return error(str(e))
    tournament = get_object_or_404(_tournaments_qs(), id=tournament_id)
    return Response(tournament_data(tournament, request.user, with_players=True))


# ---------------------------------------------------------------------------
# Чат

def _my_conversation(request, conversation_id):
    """Беседа, в которой участвует пользователь (как игрок или как владелец площадки)."""
    return get_object_or_404(
        Conversation.objects.select_related('venue', 'user'),
        Q(user=request.user) | Q(venue__owner=request.user), id=conversation_id)


@api_view(['GET', 'POST'])
def chats(request):
    if request.method == 'GET':
        items = (Conversation.objects.filter(Q(user=request.user) | Q(venue__owner=request.user))
                 .select_related('venue', 'user').order_by('-last_message_at'))
        data = [conversation_data(c, request.user) for c in items]
        # беседы без сообщений в списке не показываем
        return Response([d for d in data if d['last_text'] or d['unread']])

    if role_of(request.user) != 'user':
        return wrong_role()
    venue = get_object_or_404(Venue, id=request.data.get('venue') or 0)
    try:
        conversation = services.start_conversation(request.user, venue)
    except services.ChatError as e:
        return error(str(e), 404)
    return Response(conversation_data(conversation, request.user), status=201)


@api_view(['GET', 'POST'])
def chat_messages(request, conversation_id):
    conversation = _my_conversation(request, conversation_id)

    if request.method == 'GET':
        messages = conversation.messages.all()
        try:
            after = int(request.query_params.get('after', 0))
        except ValueError:
            after = 0
        if after:
            messages = messages.filter(id__gt=after)
        messages = list(messages.order_by('id')[:200])
        services.mark_read(request.user, conversation)
        return Response({'messages': [message_data(m, request.user) for m in messages]})

    try:
        message = services.send_message(request.user, conversation, request.data.get('text', ''))
    except services.ChatError as e:
        return error(str(e))
    return Response(message_data(message, request.user), status=201)
