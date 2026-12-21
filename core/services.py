import random
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from .models import (BlockedSlot, BookedHour, Booking, Conversation, Message, Notification, Tournament,
                     TournamentEntry, TournamentPhoto, Venue, VenuePhoto)

MAX_HOURS = 4
DAYS_AHEAD = 14
CANCEL_BEFORE_MINUTES = 60
MAX_PHOTO_BYTES = 5 * 1024 * 1024
TOURNAMENT_DAYS_AHEAD = 60
MAX_TOURNAMENT_HOURS = 8
MAX_MESSAGE_LENGTH = 1000


class BookingError(Exception):
    pass


class PhotoError(Exception):
    pass


class TournamentError(Exception):
    pass


class ChatError(Exception):
    pass


def detect_image_type(data):
    if data[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    return None


def check_photo(data):
    """Проверяет фото (JPG, PNG или WebP до 5 МБ) и возвращает его тип."""
    kind = detect_image_type(data)
    if kind is None:
        raise PhotoError('Загрузите фото в формате JPG, PNG или WebP')
    if len(data) > MAX_PHOTO_BYTES:
        raise PhotoError('Фото слишком большое, максимум 5 МБ')
    return kind


def save_photo(venue, data):
    kind = check_photo(data)
    VenuePhoto.objects.update_or_create(
        venue=venue, defaults={'data': data, 'content_type': kind})


def save_tournament_photo(tournament, data):
    kind = check_photo(data)
    TournamentPhoto.objects.update_or_create(
        tournament=tournament, defaults={'data': data, 'content_type': kind})


def now():
    return timezone.localtime()


def today():
    return timezone.localdate()


def is_past(day, hour):
    if day < today():
        return True
    return day == today() and hour <= now().hour


def normalize_phone(raw):
    """Приводит телефон к виду +996XXXXXXXXX. Пустая строка допустима.

    Принимает: +996 700 123 456, 0700123456, 700123456, 996700123456.
    Возвращает None, если номер не похож на номер телефона.
    """
    raw = (raw or '').strip()
    if not raw:
        return ''
    digits = ''.join(ch for ch in raw if ch.isdigit())
    if not all(ch.isdigit() or ch in ' +-()' for ch in raw):
        return None
    if raw.startswith('+') and not digits.startswith('996'):
        return '+' + digits if 10 <= len(digits) <= 15 else None
    if digits.startswith('996') and len(digits) == 12:
        return '+' + digits
    if digits.startswith('0') and len(digits) == 10:
        return '+996' + digits[1:]
    if len(digits) == 9:
        return '+996' + digits
    return None


def notify(user, title, text, sport='Футбол'):
    Notification.objects.create(user=user, title=title, text=text, sport=sport)


def day_slots(venue, day):
    booked = {s.hour: s for s in BookedHour.objects.filter(venue=venue, date=day)}
    blocked = set(
        BlockedSlot.objects.filter(venue=venue, date=day).values_list('hour', flat=True)
    )

    result = []
    for hour in venue.hours():
        if is_past(day, hour):
            state = 'past'
        elif hour in booked:
            state = 'booked'
        elif hour in blocked:
            state = 'blocked'
        else:
            state = 'free'

        item = {'hour': hour, 'state': state}
        if state == 'booked':
            item['booking_id'] = booked[hour].booking_id
        result.append(item)
    return result


def next_free(venue):
    for i in range(7):
        day = today() + timedelta(days=i)
        for slot in day_slots(venue, day):
            if slot['state'] == 'free':
                return {'date': day.isoformat(), 'hour': slot['hour']}
    return None


def _new_code():
    while True:
        code = f'SS-{random.randint(1000, 9999)}'
        if not Booking.objects.filter(code=code).exists():
            return code


def create_booking(user, venue, day, hours):
    if not venue.is_active:
        raise BookingError('Площадка недоступна')
    if day < today() or day > today() + timedelta(days=DAYS_AHEAD - 1):
        raise BookingError('Выберите дату в ближайшие две недели')

    hours = sorted(set(hours))
    if not hours:
        raise BookingError('Выберите время')
    if len(hours) > MAX_HOURS:
        raise BookingError(f'Максимум {MAX_HOURS} часа подряд')
    if hours != list(range(hours[0], hours[-1] + 1)):
        raise BookingError('Часы должны идти подряд')
    if any(h not in venue.hours() for h in hours):
        raise BookingError('Площадка в это время закрыта')

    states = {s['hour']: s['state'] for s in day_slots(venue, day)}
    if any(states[h] != 'free' for h in hours):
        raise BookingError('Это время уже занято')

    if BookedHour.objects.filter(booking__user=user, date=day, hour__in=hours).exists():
        raise BookingError('У вас уже есть бронь на это время')

    try:
        with transaction.atomic():
            booking = Booking.objects.create(
                code=_new_code(),
                venue=venue,
                user=user,
                date=day,
                start_hour=hours[0],
                hours_count=len(hours),
                price=venue.price * len(hours),
            )
            for hour in hours:
                BookedHour.objects.create(booking=booking, venue=venue, date=day, hour=hour)
    except IntegrityError:
        raise BookingError('Это время только что заняли')

    when = f'{day:%d.%m}, {hours[0]:02d}:00'
    notify(user, 'Бронь подтверждена', f'{venue.name}, {when}', venue.sport)
    notify(venue.owner, 'Новая бронь', f'{user.first_name} · {venue.name}, {when}', venue.sport)
    return booking


def owner_stats(owner):
    venues = Venue.objects.filter(owner=owner)
    bookings = Booking.objects.filter(venue__owner=owner, status='active')

    first_day = today()
    last_day = today() + timedelta(days=29)
    week = bookings.filter(date__range=(first_day, last_day))
    revenue = week.aggregate(total=Sum('price'))['total'] or 0

    return {
        'venues_total': venues.count(),
        'venues_active': venues.filter(is_active=True).count(),
        'today': bookings.filter(date=first_day).count(),
        'week_revenue': revenue,
    }


def _cancel(booking, who, reason=''):
    booking.status = 'cancelled'
    booking.cancelled_by = who
    booking.reason = reason
    booking.save()
    booking.slots.all().delete()


def cancel_by_player(booking):
    if booking.status != 'active':
        raise BookingError('Бронь уже отменена')
    if booking.start - now() < timedelta(minutes=CANCEL_BEFORE_MINUTES):
        raise BookingError('Отмена возможна не позже чем за 1 час')

    _cancel(booking, 'user')
    when = f'{booking.date:%d.%m}, {booking.start_hour:02d}:00'
    venue = booking.venue
    notify(booking.user, 'Бронь отменена', f'{venue.name}, {when}', venue.sport)
    notify(venue.owner, 'Бронь отменена клиентом',
           f'{booking.user.first_name} · {venue.name}, {when}', venue.sport)


def cancel_by_owner(booking, reason):
    if not booking.is_upcoming:
        raise BookingError('Эту бронь уже нельзя отменить')

    reason = reason or 'Другое'
    _cancel(booking, 'owner', reason)
    when = f'{booking.date:%d.%m}, {booking.start_hour:02d}:00'
    venue = booking.venue
    notify(booking.user, 'Бронь отменена владельцем',
           f'{venue.name}, {when}. Причина: {reason}', venue.sport)


# ---------------------------------------------------------------------------
# Турниры

def create_tournament(venue, title, day, start_hour, hours_count, fee, max_players, description='', entry_type='solo'):
    """Создаёт турнир и закрывает его часы на площадке (брони на это время невозможны)."""
    title = (title or '').strip()
    if len(title) < 3:
        raise TournamentError('Введите название турнира')
    if day < today() or day > today() + timedelta(days=TOURNAMENT_DAYS_AHEAD):
        raise TournamentError('Выберите дату в ближайшие два месяца')
    if not 1 <= hours_count <= MAX_TOURNAMENT_HOURS:
        raise TournamentError('Турнир длится от 1 до 8 часов')
    if not 2 <= max_players <= 200:
        raise TournamentError('Участников должно быть от 2 до 200')

    hours = list(range(start_hour, start_hour + hours_count))
    if any(h not in venue.hours() for h in hours):
        raise TournamentError('Площадка в это время закрыта')
    states = {s['hour']: s['state'] for s in day_slots(venue, day)}
    if any(states[h] == 'past' for h in hours):
        raise TournamentError('Это время уже прошло')
    if any(states[h] != 'free' for h in hours):
        raise TournamentError('Это время уже занято или закрыто')

    try:
        with transaction.atomic():
            tournament = Tournament.objects.create(
                venue=venue, title=title, description=(description or '').strip(), date=day,
                start_hour=start_hour, hours_count=hours_count, fee=fee, max_players=max_players,
                entry_type=entry_type)
            for hour in hours:
                BlockedSlot.objects.create(venue=venue, date=day, hour=hour, tournament=tournament)
    except IntegrityError:
        raise TournamentError('Это время только что заняли')
    return tournament


def _when(tournament):
    return f'{tournament.date:%d.%m}, {tournament.start_hour:02d}:00'


MIN_TEAM_SIZE = 2
MAX_TEAM_SIZE = 20


def join_tournament(user, tournament_id, team_name='', team_size=1):
    team_name = (team_name or '').strip()[:40]
    try:
        with transaction.atomic():
            tournament = Tournament.objects.select_for_update().select_related('venue__owner').get(id=tournament_id)
            if not tournament.is_upcoming:
                raise TournamentError('Запись на этот турнир закрыта')
            if tournament.entry_type == 'team':
                if not team_name:
                    raise TournamentError('Введите название команды')
                try:
                    team_size = int(team_size)
                except (TypeError, ValueError):
                    raise TournamentError('Укажите, сколько игроков в команде')
                if not MIN_TEAM_SIZE <= team_size <= MAX_TEAM_SIZE:
                    raise TournamentError(f'В команде должно быть от {MIN_TEAM_SIZE} до {MAX_TEAM_SIZE} игроков')
            else:
                team_name, team_size = '', 1
            if tournament.entries.filter(user=user).exists():
                raise TournamentError('Вы уже записаны на этот турнир')
            taken = sum(e.team_size for e in tournament.entries.all())
            left = tournament.max_players - taken
            if left <= 0:
                raise TournamentError('Мест больше нет')
            if team_size > left:
                raise TournamentError(f'Мест не хватает: осталось {left}, а в команде {team_size}')
            TournamentEntry.objects.create(
                tournament=tournament, user=user, team_name=team_name, team_size=team_size)
    except IntegrityError:
        raise TournamentError('Вы уже записаны на этот турнир')
    venue = tournament.venue
    notify(user, 'Вы записаны на турнир', f'{tournament.title}, {_when(tournament)}', venue.sport)
    notify(venue.owner, 'Новый участник турнира', f'{team_name} ({team_size} игр., {user.first_name}) · {tournament.title}' if team_name else f'{user.first_name} · {tournament.title}', venue.sport)
    return tournament


def leave_tournament(user, tournament):
    if tournament.status != 'open' or tournament.start <= now():
        raise TournamentError('Выйти из турнира уже нельзя')
    deleted, _ = TournamentEntry.objects.filter(tournament=tournament, user=user).delete()
    if not deleted:
        raise TournamentError('Вы не записаны на этот турнир')


def cancel_tournament(tournament):
    if not tournament.is_upcoming:
        raise TournamentError('Этот турнир уже нельзя отменить')
    players = list(tournament.entries.select_related('user'))
    with transaction.atomic():
        tournament.status = 'cancelled'
        tournament.save(update_fields=['status'])
        tournament.blocked_slots.all().delete()
    for entry in players:
        notify(entry.user, 'Турнир отменён', f'{tournament.title}, {_when(tournament)}', tournament.venue.sport)


# ---------------------------------------------------------------------------
# Чат

def start_conversation(user, venue):
    """Игрок открывает беседу с владельцем площадки (или возвращается к уже начатой)."""
    if not venue.is_active:
        raise ChatError('Площадка недоступна')
    conversation, _ = Conversation.objects.get_or_create(user=user, venue=venue)
    return conversation


def send_message(user, conversation, text):
    text = (text or '').strip()
    if not text:
        raise ChatError('Напишите сообщение')
    if len(text) > MAX_MESSAGE_LENGTH:
        raise ChatError('Сообщение слишком длинное, максимум 1000 символов')
    with transaction.atomic():
        message = Message.objects.create(conversation=conversation, sender=user, text=text)
        conversation.last_message_at = message.created_at
        conversation.save(update_fields=['last_message_at'])
    return message


def mark_read(user, conversation):
    """Сообщения собеседника, которые пользователь только что открыл, считаются прочитанными."""
    conversation.messages.filter(is_read=False).exclude(sender=user).update(is_read=True)
