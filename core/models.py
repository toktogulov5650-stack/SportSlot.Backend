from datetime import datetime, time, timedelta

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


# Удобства площадки: ключи, которые хранятся в базе и понимает приложение.
AMENITIES = ['parking', 'shower', 'lockers', 'lighting', 'cafe', 'wifi', 'seats', 'rental']


class Profile(models.Model):

    ROLES = [
        ('user', 'Игрок'),
        ('owner', 'Владелец'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    role = models.CharField(max_length=10, choices=ROLES, default='user')

    def __str__(self):
        return f'{self.user.first_name} ({self.get_role_display()})'


class Venue(models.Model):

    SPORTS = [
        ('Футбол', 'Футбол'),
        ('Теннис', 'Теннис'),
        ('Волейбол', 'Волейбол'),
        ('Баскетбол', 'Баскетбол'),
        ('Бильярд', 'Бильярд'),
    ]

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='venues')
    sport = models.CharField(max_length=20, choices=SPORTS)
    name = models.CharField(max_length=100)
    address = models.CharField(max_length=200)
    phone = models.CharField(max_length=20, blank=True, default='', help_text='Контактный телефон, +996XXXXXXXXX')
    price = models.PositiveIntegerField(help_text='Цена за час, сом')
    rating = models.FloatField(default=0)
    surface = models.CharField(max_length=30, default='Газон')
    capacity = models.CharField(max_length=20, default='5×5')
    open_hour = models.PositiveSmallIntegerField(default=10)
    close_hour = models.PositiveSmallIntegerField(default=22)
    is_active = models.BooleanField(default=True)
    amenities = models.JSONField(default=list, blank=True, help_text='Удобства: parking, shower, lockers, ...')

    def hours(self):
        return list(range(self.open_hour, self.close_hour))

    def __str__(self):
        return self.name


class VenuePhoto(models.Model):

    venue = models.OneToOneField(Venue, on_delete=models.CASCADE, related_name='photo')
    data = models.BinaryField()
    content_type = models.CharField(max_length=30)
    updated_at = models.DateTimeField(auto_now=True)


class TournamentPhoto(models.Model):

    tournament = models.OneToOneField('Tournament', on_delete=models.CASCADE, related_name='photo')
    data = models.BinaryField()
    content_type = models.CharField(max_length=30)
    updated_at = models.DateTimeField(auto_now=True)


class BlockedSlot(models.Model):

    venue = models.ForeignKey(Venue, on_delete=models.CASCADE, related_name='blocked_slots')
    date = models.DateField()
    hour = models.PositiveSmallIntegerField()
    # Если час закрыт из-за турнира, здесь ссылка на него (владелец такой час вручную не откроет).
    tournament = models.ForeignKey('Tournament', null=True, blank=True, on_delete=models.CASCADE,
                                   related_name='blocked_slots')

    class Meta:
        unique_together = ('venue', 'date', 'hour')


class Booking(models.Model):

    STATUSES = [
        ('active', 'Активна'),
        ('cancelled', 'Отменена'),
    ]

    code = models.CharField(max_length=10, unique=True)
    venue = models.ForeignKey(Venue, on_delete=models.CASCADE, related_name='bookings')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='bookings')
    date = models.DateField()
    start_hour = models.PositiveSmallIntegerField()
    hours_count = models.PositiveSmallIntegerField(default=1)
    price = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=STATUSES, default='active')
    cancelled_by = models.CharField(max_length=10, blank=True)
    reason = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def start(self):
        return timezone.make_aware(datetime.combine(self.date, time(self.start_hour)))

    @property
    def end(self):
        return self.start + timedelta(hours=self.hours_count)

    @property
    def is_upcoming(self):
        return self.status == 'active' and self.end > timezone.localtime()

    def __str__(self):
        return f'{self.code} {self.venue.name} {self.date}'


class BookedHour(models.Model):

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='slots')
    venue = models.ForeignKey(Venue, on_delete=models.CASCADE)
    date = models.DateField()
    hour = models.PositiveSmallIntegerField()

    class Meta:
        unique_together = ('venue', 'date', 'hour')


class Notification(models.Model):

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
    title = models.CharField(max_length=100)
    text = models.CharField(max_length=300)
    sport = models.CharField(max_length=20, default='Футбол')
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class Favorite(models.Model):

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='favorites')
    venue = models.ForeignKey(Venue, on_delete=models.CASCADE)

    class Meta:
        unique_together = ('user', 'venue')


class Tournament(models.Model):

    STATUSES = [
        ('open', 'Идёт набор'),
        ('cancelled', 'Отменён'),
    ]

    ENTRY_TYPES = [
        ('solo', 'Одиночные игроки'),
        ('team', 'Команды'),
    ]

    venue = models.ForeignKey(Venue, on_delete=models.CASCADE, related_name='tournaments')
    title = models.CharField(max_length=100)
    description = models.CharField(max_length=300, blank=True)
    date = models.DateField()
    start_hour = models.PositiveSmallIntegerField()
    hours_count = models.PositiveSmallIntegerField(default=2)
    fee = models.PositiveIntegerField(default=0, help_text='Взнос с игрока, сом')
    max_players = models.PositiveSmallIntegerField(default=10)
    status = models.CharField(max_length=10, choices=STATUSES, default='open')
    entry_type = models.CharField(max_length=5, choices=ENTRY_TYPES, default='solo',
                                  help_text='solo: записываются отдельные игроки, team: записываются команды')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['date', 'start_hour']

    @property
    def start(self):
        return timezone.make_aware(datetime.combine(self.date, time(self.start_hour)))

    @property
    def end(self):
        return self.start + timedelta(hours=self.hours_count)

    @property
    def is_finished(self):
        return self.end <= timezone.localtime()

    @property
    def is_upcoming(self):
        return self.status == 'open' and not self.is_finished

    def __str__(self):
        return f'{self.title} {self.date}'


class TournamentEntry(models.Model):

    tournament = models.ForeignKey(Tournament, on_delete=models.CASCADE, related_name='entries')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='tournament_entries')
    team_name = models.CharField(max_length=40, blank=True, default='', help_text='Название команды')
    team_size = models.PositiveSmallIntegerField(default=1, help_text='Сколько игроков записано (1 для одиночной записи)')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('tournament', 'user')
        ordering = ['created_at']


class Conversation(models.Model):
    """Переписка игрока с владельцем площадки. На пару «игрок + площадка» одна беседа."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='conversations')
    venue = models.ForeignKey(Venue, on_delete=models.CASCADE, related_name='conversations')
    last_message_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ('user', 'venue')
        ordering = ['-last_message_at']


class Message(models.Model):

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sent_messages')
    text = models.CharField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False, help_text='Прочитано получателем')

    class Meta:
        ordering = ['id']
