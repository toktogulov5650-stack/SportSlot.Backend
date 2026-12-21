import base64
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from . import services
from .models import BookedHour, Booking, Conversation, Message, Notification, Profile, Tournament, Venue


def make_user(email, role, name='Тест'):
    user = User.objects.create_user(username=email, email=email, password='123456', first_name=name)
    Profile.objects.create(user=user, role=role)
    return user


def client_for(user):
    token = Token.objects.create(user=user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')
    return client


class BaseTest(TestCase):

    def setUp(self):
        self.player = make_user('player@gmail.com', 'user', 'Игрок')
        self.player2 = make_user('player2@gmail.com', 'user', 'Второй игрок')
        self.owner = make_user('owner@gmail.com', 'owner', 'Владелец')
        self.owner2 = make_user('owner2@gmail.com', 'owner', 'Другой владелец')

        self.venue = self.make_venue(self.owner, 'Тестовая арена')

        self.pc = client_for(self.player)
        self.pc2 = client_for(self.player2)
        self.oc = client_for(self.owner)
        self.oc2 = client_for(self.owner2)
        self.day = services.today() + timedelta(days=1)

    def make_venue(self, owner, name):
        return Venue.objects.create(owner=owner, sport='Футбол', name=name, address='ул. Тестовая, 1',
                                    price=1000, open_hour=0, close_hour=24)

    def book(self, client, hours, venue=None):
        venue = venue or self.venue
        return client.post('/api/bookings/', {'venue': venue.id, 'date': self.day.isoformat(),
                                              'hours': hours}, format='json')


class AuthTests(BaseTest):
    def test_register_login_and_me(self):
        client = APIClient()
        r = client.post('/api/auth/register/', {'name': 'Аня', 'email': 'Anya@Gmail.com',
                                                'password': '123456', 'role': 'owner'}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['user']['email'], 'anya@gmail.com')
        self.assertEqual(r.data['user']['role'], 'owner')

        r = client.post('/api/auth/login/', {'email': 'anya@gmail.com', 'password': '123456'}, format='json')
        self.assertEqual(r.status_code, 200)
        client.credentials(HTTP_AUTHORIZATION=f"Token {r.data['token']}")
        self.assertEqual(client.get('/api/auth/me/').data['name'], 'Аня')

    def test_duplicate_email_is_rejected(self):
        r = APIClient().post('/api/auth/register/', {'name': 'Аня', 'email': 'player@gmail.com',
                                                      'password': '123456', 'role': 'user'}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('error', r.data)

    def test_short_password_is_rejected(self):
        r = APIClient().post('/api/auth/register/', {'name': 'Аня', 'email': 'a@gmail.com',
                                                      'password': '123', 'role': 'user'}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_wrong_password(self):
        r = APIClient().post('/api/auth/login/', {'email': 'player@gmail.com', 'password': 'nope'}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_api_needs_token(self):
        self.assertEqual(APIClient().get('/api/bookings/').status_code, 401)


class BookingTests(BaseTest):
    def test_book_and_slot_becomes_busy(self):
        r = self.book(self.pc, [10, 11])
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['price'], 2000)
        self.assertTrue(r.data['code'].startswith('SS-'))

        r = self.pc2.get(f'/api/venues/{self.venue.id}/slots/?date={self.day.isoformat()}')
        states = {s['hour']: s['state'] for s in r.data['slots']}
        self.assertEqual(states[10], 'booked')
        self.assertEqual(states[12], 'free')

    def test_double_booking_is_forbidden(self):
        self.assertEqual(self.book(self.pc, [18]).status_code, 201)
        r = self.book(self.pc2, [18])
        self.assertEqual(r.status_code, 400)
        self.assertIn('занято', r.data['error'])

    def test_database_itself_blocks_duplicate_hour(self):
        self.book(self.pc, [18])
        booking = Booking.objects.get()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                BookedHour.objects.create(booking=booking, venue=self.venue, date=self.day, hour=18)

    def test_hours_must_be_in_a_row(self):
        self.assertEqual(self.book(self.pc, [10, 12]).status_code, 400)

    def test_max_four_hours(self):
        self.assertEqual(self.book(self.pc, [10, 11, 12, 13, 14]).status_code, 400)
        self.assertEqual(self.book(self.pc, [10, 11, 12, 13]).status_code, 201)

    def test_owner_cannot_book(self):
        self.assertEqual(self.book(self.oc, [10]).status_code, 403)

    def test_player_cannot_be_in_two_places(self):
        other = self.make_venue(self.owner2, 'Другая арена')
        self.assertEqual(self.book(self.pc, [10]).status_code, 201)
        self.assertEqual(self.book(self.pc, [10], venue=other).status_code, 400)

    def test_past_date_is_rejected(self):
        yesterday = (services.today() - timedelta(days=1)).isoformat()
        r = self.pc.post('/api/bookings/', {'venue': self.venue.id, 'date': yesterday, 'hours': [10]},
                         format='json')
        self.assertEqual(r.status_code, 400)

    def test_players_see_only_their_bookings(self):
        self.book(self.pc, [10])
        self.book(self.pc2, [12])
        self.assertEqual(len(self.pc.get('/api/bookings/').data), 1)

    def test_booking_creates_notifications(self):
        self.book(self.pc, [10])
        self.assertEqual(self.pc.get('/api/notifications/').data[0]['title'], 'Бронь подтверждена')
        self.assertEqual(self.oc.get('/api/notifications/').data[0]['title'], 'Новая бронь')


class CancelTests(BaseTest):
    def test_player_cancel_frees_the_slot(self):
        booking_id = self.book(self.pc, [10]).data['id']
        r = self.pc.post(f'/api/bookings/{booking_id}/cancel/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['status'], 'cancelled')
        self.assertEqual(self.book(self.pc2, [10]).status_code, 201)

    def test_player_cannot_cancel_less_than_hour_before(self):
        booking_id = self.book(self.pc, [10]).data['id']
        booking = Booking.objects.get(id=booking_id)
        half_hour_before = booking.start - timedelta(minutes=30)
        with patch('core.services.now', return_value=half_hour_before):
            r = self.pc.post(f'/api/bookings/{booking_id}/cancel/')
        self.assertEqual(r.status_code, 400)

    def test_stranger_cannot_cancel(self):
        booking_id = self.book(self.pc, [10]).data['id']
        self.assertEqual(self.pc2.post(f'/api/bookings/{booking_id}/cancel/').status_code, 404)
        self.assertEqual(self.oc2.post(f'/api/bookings/{booking_id}/cancel/').status_code, 404)

    def test_owner_cancel_with_reason_notifies_player(self):
        booking_id = self.book(self.pc, [10]).data['id']
        r = self.oc.post(f'/api/bookings/{booking_id}/cancel/', {'reason': 'Ремонт площадки'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['cancelled_by'], 'owner')
        note = self.pc.get('/api/notifications/').data[0]
        self.assertIn('Ремонт площадки', note['text'])


class OwnerTests(BaseTest):
    def test_player_cannot_use_owner_endpoints(self):
        self.assertEqual(self.pc.get('/api/owner/venues/').status_code, 403)
        self.assertEqual(self.pc.post('/api/owner/venues/', {}, format='json').status_code, 403)

    def test_owner_creates_and_edits_venue(self):
        data = {'sport': 'Теннис', 'name': 'Новый корт', 'address': 'ул. Новая, 5', 'price': 800,
                'surface': 'Хард', 'capacity': '2–4', 'open_hour': 9, 'close_hour': 21}
        r = self.oc.post('/api/owner/venues/', data, format='json')
        self.assertEqual(r.status_code, 201)
        venue_id = r.data['id']
        self.assertEqual(Venue.objects.get(id=venue_id).owner, self.owner)

        r = self.oc.patch(f'/api/owner/venues/{venue_id}/', {'price': 900}, format='json')
        self.assertEqual(r.data['price'], 900)

        r = self.oc.patch(f'/api/owner/venues/{venue_id}/', {'close_hour': 8}, format='json')
        self.assertEqual(r.status_code, 400)

        self.assertEqual(self.oc2.patch(f'/api/owner/venues/{venue_id}/', {'price': 1}, format='json').status_code, 404)

    def test_venue_phone_is_normalized(self):
        data = {'sport': 'Теннис', 'name': 'Корт', 'address': 'ул. Новая, 5', 'price': 800,
                'surface': 'Хард', 'capacity': '2–4', 'open_hour': 9, 'close_hour': 21}
        for raw in ('0700 123 456', '700123456', '+996 (700) 123-456', '996700123456'):
            r = self.oc.post('/api/owner/venues/', {**data, 'phone': raw}, format='json')
            self.assertEqual(r.status_code, 201, raw)
            self.assertEqual(r.data['phone'], '+996700123456')

        r = self.oc.post('/api/owner/venues/', {**data, 'phone': 'abc123'}, format='json')
        self.assertEqual(r.status_code, 400)
        r = self.oc.post('/api/owner/venues/', {**data, 'phone': '12345'}, format='json')
        self.assertEqual(r.status_code, 400)
        # без телефона площадку можно сохранить
        self.assertEqual(self.oc.post('/api/owner/venues/', data, format='json').status_code, 201)

    def test_hidden_venue_is_not_in_catalog(self):
        self.oc.patch(f'/api/owner/venues/{self.venue.id}/', {'is_active': False}, format='json')
        self.assertEqual(len(self.pc.get('/api/venues/').data), 0)
        self.assertEqual(len(self.oc.get('/api/owner/venues/').data), 1)

    def test_block_slot_prevents_booking(self):
        url = f'/api/owner/venues/{self.venue.id}/block/'
        body = {'date': self.day.isoformat(), 'hour': 15}
        self.assertTrue(self.oc.post(url, body, format='json').data['blocked'])
        self.assertEqual(self.book(self.pc, [15]).status_code, 400)
        self.assertFalse(self.oc.post(url, body, format='json').data['blocked'])
        self.assertEqual(self.book(self.pc, [15]).status_code, 201)

    def test_cannot_block_booked_hour(self):
        self.book(self.pc, [15])
        r = self.oc.post(f'/api/owner/venues/{self.venue.id}/block/',
                         {'date': self.day.isoformat(), 'hour': 15}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_owner_sees_client_name_but_player_does_not(self):
        self.book(self.pc, [15])
        url = f'/api/venues/{self.venue.id}/slots/?date={self.day.isoformat()}'
        owner_slot = [s for s in self.oc.get(url).data['slots'] if s['hour'] == 15][0]
        player_slot = [s for s in self.pc2.get(url).data['slots'] if s['hour'] == 15][0]
        self.assertEqual(owner_slot['user_name'], 'Игрок')
        self.assertNotIn('user_name', player_slot)

    def test_cannot_delete_venue_with_future_booking(self):
        self.book(self.pc, [10])
        self.assertEqual(self.oc.delete(f'/api/owner/venues/{self.venue.id}/').status_code, 400)
        Booking.objects.all().delete()
        self.assertEqual(self.oc.delete(f'/api/owner/venues/{self.venue.id}/').status_code, 204)

    def test_owner_sees_only_bookings_of_own_venues(self):
        other = self.make_venue(self.owner2, 'Чужая арена')
        self.book(self.pc, [10])
        self.book(self.pc, [12], venue=other)
        mine = self.oc.get('/api/bookings/').data
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]['venue_name'], 'Тестовая арена')


PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')


def b64(data):
    return base64.b64encode(data).decode()


class PhotoTests(BaseTest):
    def url(self):
        return f'/api/owner/venues/{self.venue.id}/photo/'

    def test_owner_uploads_photo_and_everyone_sees_it(self):
        r = self.oc.post(self.url(), {'image': b64(PNG)}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertIsNotNone(r.data['photo_url'])

        anonymous = APIClient().get(f'/api/venues/{self.venue.id}/photo/')
        self.assertEqual(anonymous.status_code, 200)
        self.assertEqual(anonymous['Content-Type'], 'image/png')
        self.assertEqual(anonymous.content, PNG)

        listed = self.pc.get('/api/venues/').data[0]
        self.assertTrue(listed['photo_url'].startswith(f'/api/venues/{self.venue.id}/photo/'))

    def test_venue_without_photo_has_no_url(self):
        self.assertIsNone(self.pc.get('/api/venues/').data[0]['photo_url'])
        self.assertEqual(APIClient().get(f'/api/venues/{self.venue.id}/photo/').status_code, 404)

    def test_not_an_image_is_rejected(self):
        r = self.oc.post(self.url(), {'image': b64(b'this is not a picture')}, format='json')
        self.assertEqual(r.status_code, 400)
        r = self.oc.post(self.url(), {'image': '%%%'}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_too_big_photo_is_rejected(self):
        big = PNG + b'0' * (services.MAX_PHOTO_BYTES + 1)
        r = self.oc.post(self.url(), {'image': b64(big)}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('большое', r.data['error'])

    def test_photo_up_to_five_megabytes_is_accepted(self):
        big = PNG + b'0' * (4 * 1024 * 1024 + 500 * 1024)
        r = self.oc.post(self.url(), {'image': b64(big)}, format='json')
        self.assertEqual(r.status_code, 200)
        saved = APIClient().get(f'/api/venues/{self.venue.id}/photo/')
        self.assertEqual(len(saved.content), len(big))

    def test_only_the_owner_can_upload(self):
        self.assertEqual(self.pc.post(self.url(), {'image': b64(PNG)}, format='json').status_code, 403)
        self.assertEqual(self.oc2.post(self.url(), {'image': b64(PNG)}, format='json').status_code, 404)

    def test_owner_can_replace_and_delete_photo(self):
        self.oc.post(self.url(), {'image': b64(PNG)}, format='json')
        self.oc.post(self.url(), {'image': b64(PNG)}, format='json')
        r = self.oc.delete(self.url())
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.data['photo_url'])
        self.assertEqual(APIClient().get(f'/api/venues/{self.venue.id}/photo/').status_code, 404)


class SportCategoryTests(BaseTest):
    def test_owner_can_create_billiards_venue(self):
        r = self.oc.post('/api/owner/venues/', {
            'sport': 'Бильярд', 'name': 'Pool Club', 'address': 'г. Ош, ул. Ленина, 1',
            'price': 500, 'surface': 'Сукно', 'capacity': '2–4', 'open_hour': 10, 'close_hour': 23,
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['sport'], 'Бильярд')
        sports = {v['sport'] for v in self.pc.get('/api/venues/').data}
        self.assertIn('Бильярд', sports)

    def test_unknown_sport_is_rejected(self):
        r = self.oc.post('/api/owner/venues/', {
            'sport': 'Шахматы', 'name': 'Клуб', 'address': 'ул. Тестовая, 1', 'price': 500,
            'surface': 'Паркет', 'capacity': '2–4', 'open_hour': 10, 'close_hour': 22,
        }, format='json')
        self.assertEqual(r.status_code, 400)


class OwnerStatsTests(BaseTest):
    url = '/api/owner/stats/'

    def test_empty_owner_has_zeros(self):
        r = self.oc.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data, {'venues_total': 1, 'venues_active': 1, 'today': 0, 'week_revenue': 0})

    def test_counts_inactive_venues_and_week_revenue(self):
        self.book(self.pc, [10, 11])  # завтра, 2 часа по 1000
        self.venue.is_active = False
        self.venue.save()
        self.make_venue(self.owner, 'Вторая арена')
        r = self.oc.get(self.url)
        self.assertEqual((r.data['venues_total'], r.data['venues_active']), (2, 1))
        self.assertEqual((r.data['today'], r.data['week_revenue']), (0, 2000))

    def test_cancelled_and_far_bookings_are_not_counted(self):
        booking = self.pc.post('/api/bookings/', {'venue': self.venue.id, 'date': self.day.isoformat(),
                                                  'hours': [10]}, format='json').data
        self.pc.post(f"/api/bookings/{booking['id']}/cancel/")
        self.assertEqual(self.oc.get(self.url).data['week_revenue'], 0)

    def test_other_owners_data_is_not_mixed_in(self):
        self.book(self.pc, [10])
        self.assertEqual(self.oc2.get(self.url).data['week_revenue'], 0)

    def test_only_owner_can_see_stats(self):
        self.assertEqual(self.pc.get(self.url).status_code, 403)


class MiscTests(BaseTest):
    def test_favorite_toggle(self):
        url = f'/api/venues/{self.venue.id}/favorite/'
        self.assertTrue(self.pc.post(url).data['is_favorite'])
        self.assertTrue(self.pc.get('/api/venues/').data[0]['is_favorite'])
        self.assertFalse(self.pc.post(url).data['is_favorite'])

    def test_notifications_read(self):
        self.book(self.pc, [10])
        self.assertFalse(self.pc.get('/api/notifications/').data[0]['is_read'])
        self.pc.post('/api/notifications/read/')
        self.assertTrue(self.pc.get('/api/notifications/').data[0]['is_read'])

    def test_venues_list_has_next_free(self):
        item = self.pc.get('/api/venues/').data[0]
        self.assertIsNotNone(item['next_free'])


class TournamentTests(BaseTest):

    def setUp(self):
        super().setUp()
        self.player3 = make_user('player3@gmail.com', 'user', 'Третий игрок')
        self.pc3 = client_for(self.player3)

    def create(self, client=None, **kw):
        data = {'venue': self.venue.id, 'title': 'Кубок весны', 'date': self.day.isoformat(),
                'start_hour': 10, 'hours_count': 2, 'fee': 200, 'max_players': 2}
        data.update(kw)
        return (client or self.oc).post('/api/owner/tournaments/', data, format='json')

    def states(self):
        return {s['hour']: s['state'] for s in services.day_slots(self.venue, self.day)}

    def test_owner_creates_tournament_and_hours_are_blocked(self):
        r = self.create()
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['players_count'], 0)
        st = self.states()
        self.assertEqual((st[10], st[11], st[12]), ('blocked', 'blocked', 'free'))

    def test_team_name_is_shown_instead_of_user_name(self):
        t = self.create(max_players=3, entry_type='team').data
        self.assertEqual(self.pc.post(f"/api/tournaments/{t['id']}/join/", {'team_name': '  Барсы  ', 'team_size': 2}, format='json').status_code, 200)
        self.assertEqual(self.pc2.post(f"/api/tournaments/{t['id']}/join/", {'team_name': 'Волки', 'team_size': 1}, format='json').status_code, 400)
        self.assertEqual(self.pc2.post(f"/api/tournaments/{t['id']}/join/", {}, format='json').status_code, 400)
        r = self.pc.get(f"/api/tournaments/{t['id']}/")
        self.assertEqual(r.data['players'], ['Барсы · 2'])
        self.assertEqual(r.data['players_count'], 2)

    def test_team_size_limits(self):
        t = self.create(max_players=5, entry_type='team').data
        url = f"/api/tournaments/{t['id']}/join/"
        self.assertEqual(self.pc.post(url, {'team_name': 'Орлы', 'team_size': 1}, format='json').status_code, 400)
        self.assertEqual(self.pc.post(url, {'team_name': 'Орлы', 'team_size': 6}, format='json').status_code, 400)
        self.assertEqual(self.pc.post(url, {'team_name': 'Орлы', 'team_size': 4}, format='json').status_code, 200)
        r = self.pc2.post(url, {'team_name': 'Волки', 'team_size': 2}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('осталось 1', r.data['error'])
        self.assertEqual(self.pc2.post(url, {'team_name': 'Волки', 'team_size': 1}, format='json').status_code, 400)
        self.assertEqual(self.pc3.post(url, {'team_name': 'Лисы', 'team_size': 2}, format='json').status_code, 400)

    def test_solo_tournament_ignores_team(self):
        t = self.create(max_players=3).data
        self.assertEqual(t['entry_type'], 'solo')
        url = f"/api/tournaments/{t['id']}/join/"
        self.assertEqual(self.pc.post(url, {'team_name': 'Орлы', 'team_size': 5}, format='json').status_code, 200)
        r = self.pc.get(f"/api/tournaments/{t['id']}/")
        self.assertEqual((r.data['players'], r.data['players_count']), (['Игрок'], 1))

    def test_tournament_photo_upload_replace_and_delete(self):
        t = self.create().data
        self.assertIsNone(t['photo_url'])
        url = f"/api/owner/tournaments/{t['id']}/photo/"
        r = self.oc.post(url, {'image': b64(PNG)}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data['photo_url'].startswith(f"/api/tournaments/{t['id']}/photo/"))

        shown = APIClient().get(f"/api/tournaments/{t['id']}/photo/")
        self.assertEqual((shown.status_code, shown['Content-Type'], shown.content), (200, 'image/png', PNG))
        self.assertTrue(self.pc.get('/api/tournaments/').data[0]['photo_url'])

        self.assertEqual(self.oc.post(url, {'image': b64(PNG)}, format='json').status_code, 200)
        r = self.oc.delete(url)
        self.assertIsNone(r.data['photo_url'])
        self.assertEqual(APIClient().get(f"/api/tournaments/{t['id']}/photo/").status_code, 404)

    def test_tournament_photo_limits_and_access(self):
        t = self.create().data
        url = f"/api/owner/tournaments/{t['id']}/photo/"
        big = PNG + b'0' * (services.MAX_PHOTO_BYTES + 1)
        r = self.oc.post(url, {'image': b64(big)}, format='json')
        self.assertEqual((r.status_code, 'большое' in r.data['error']), (400, True))
        self.assertEqual(self.oc.post(url, {'image': b64(b'not a picture')}, format='json').status_code, 400)
        ok = PNG + b'0' * (4 * 1024 * 1024 + 500 * 1024)
        self.assertEqual(self.oc.post(url, {'image': b64(ok)}, format='json').status_code, 200)
        self.assertEqual(self.pc.post(url, {'image': b64(PNG)}, format='json').status_code, 403)
        self.assertEqual(self.oc2.post(url, {'image': b64(PNG)}, format='json').status_code, 404)

    def test_only_owner_of_venue_can_create(self):
        self.assertEqual(self.create(self.pc).status_code, 403)
        self.assertEqual(self.create(self.oc2).status_code, 404)

    def test_cannot_create_over_booking_or_in_the_past(self):
        self.assertEqual(self.book(self.pc, [10]).status_code, 201)
        r = self.create()
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data['error'], 'Это время уже занято или закрыто')
        past = (services.today() - timedelta(days=1)).isoformat()
        self.assertEqual(self.create(date=past).status_code, 400)
        self.assertEqual(Tournament.objects.count(), 0)

    def test_two_tournaments_cannot_overlap(self):
        self.assertEqual(self.create().status_code, 201)
        self.assertEqual(self.create(start_hour=11).status_code, 400)
        self.assertEqual(self.create(start_hour=12).status_code, 201)

    def test_tournament_hours_cannot_be_booked_or_unblocked(self):
        self.create()
        self.assertEqual(self.book(self.pc, [10]).status_code, 400)
        r = self.oc.post(f'/api/owner/venues/{self.venue.id}/block/',
                         {'date': self.day.isoformat(), 'hour': 10}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data['error'], 'Этот час занят турниром')

    def test_validation_of_fields(self):
        self.assertEqual(self.create(title='ab').status_code, 400)
        self.assertEqual(self.create(max_players=1).status_code, 400)
        self.assertEqual(self.create(hours_count=0).status_code, 400)
        self.assertEqual(self.create(hours_count=9).status_code, 400)
        far = (services.today() + timedelta(days=90)).isoformat()
        self.assertEqual(self.create(date=far).status_code, 400)

    def test_player_joins_once_and_sees_it(self):
        tid = self.create().data['id']
        r = self.pc.post(f'/api/tournaments/{tid}/join/')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data['joined'])
        self.assertEqual(r.data['players_count'], 1)
        self.assertEqual(r.data['players'], ['Игрок'])
        self.assertEqual(self.pc.post(f'/api/tournaments/{tid}/join/').status_code, 400)
        self.assertTrue(Notification.objects.filter(user=self.player, title='Вы записаны на турнир').exists())
        self.assertTrue(Notification.objects.filter(user=self.owner, title='Новый участник турнира').exists())
        listed = self.pc.get('/api/tournaments/').data
        self.assertEqual([x['joined'] for x in listed], [True])
        self.assertEqual([x['joined'] for x in self.pc2.get('/api/tournaments/').data], [False])

    def test_tournament_cannot_overfill(self):
        tid = self.create(max_players=2).data['id']
        self.assertEqual(self.pc.post(f'/api/tournaments/{tid}/join/').status_code, 200)
        self.assertEqual(self.pc2.post(f'/api/tournaments/{tid}/join/').status_code, 200)
        r = self.pc3.post(f'/api/tournaments/{tid}/join/')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data['error'], 'Мест больше нет')

    def test_owner_cannot_join(self):
        tid = self.create().data['id']
        self.assertEqual(self.oc.post(f'/api/tournaments/{tid}/join/').status_code, 403)

    def test_player_can_leave_and_place_is_freed(self):
        tid = self.create(max_players=2).data['id']
        self.pc.post(f'/api/tournaments/{tid}/join/')
        self.pc2.post(f'/api/tournaments/{tid}/join/')
        self.assertEqual(self.pc3.post(f'/api/tournaments/{tid}/leave/').status_code, 400)
        r = self.pc.post(f'/api/tournaments/{tid}/leave/')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.data['joined'])
        self.assertEqual(self.pc3.post(f'/api/tournaments/{tid}/join/').status_code, 200)

    def test_cancel_frees_hours_and_notifies_players(self):
        tid = self.create().data['id']
        self.pc.post(f'/api/tournaments/{tid}/join/')
        self.assertEqual(self.oc2.post(f'/api/owner/tournaments/{tid}/cancel/').status_code, 404)
        self.assertEqual(self.pc.post(f'/api/owner/tournaments/{tid}/cancel/').status_code, 403)
        r = self.oc.post(f'/api/owner/tournaments/{tid}/cancel/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['status'], 'cancelled')
        self.assertEqual(self.states()[10], 'free')
        self.assertTrue(Notification.objects.filter(user=self.player, title='Турнир отменён').exists())
        self.assertEqual(self.pc2.post(f'/api/tournaments/{tid}/join/').status_code, 400)
        self.assertEqual(self.oc.post(f'/api/owner/tournaments/{tid}/cancel/').status_code, 400)
        self.assertEqual(self.book(self.pc, [10]).status_code, 201)

    def test_list_shows_only_open_future_tournaments_with_filter(self):
        a = self.create().data['id']
        b = self.create(start_hour=14, title='Второй').data['id']
        self.oc.post(f'/api/owner/tournaments/{b}/cancel/')
        self.assertEqual([x['id'] for x in self.pc.get('/api/tournaments/').data], [a])
        self.assertEqual(self.pc.get('/api/tournaments/?sport=Теннис').data, [])
        own = self.oc.get('/api/owner/tournaments/').data
        self.assertEqual(sorted(x['id'] for x in own), sorted([a, b]))
        self.assertEqual(self.oc2.get('/api/owner/tournaments/').data, [])
        self.assertEqual(self.pc.get('/api/owner/tournaments/').status_code, 403)

    def test_finished_tournament_is_not_listed_and_cannot_be_joined(self):
        tid = self.create().data['id']
        Tournament.objects.filter(id=tid).update(date=services.today() - timedelta(days=1))
        self.assertEqual(self.pc.get('/api/tournaments/').data, [])
        self.assertEqual(self.pc.post(f'/api/tournaments/{tid}/join/').status_code, 400)

    def test_venue_with_upcoming_tournament_cannot_be_deleted(self):
        tid = self.create().data['id']
        r = self.oc.delete(f'/api/owner/venues/{self.venue.id}/')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data['error'], 'Сначала отмените будущие турниры')
        self.oc.post(f'/api/owner/tournaments/{tid}/cancel/')
        self.assertEqual(self.oc.delete(f'/api/owner/venues/{self.venue.id}/').status_code, 204)

    def test_hidden_venue_tournament_is_not_listed(self):
        self.create()
        Venue.objects.filter(id=self.venue.id).update(is_active=False)
        self.assertEqual(self.pc.get('/api/tournaments/').data, [])


class ChatTests(BaseTest):

    def start(self, client=None, venue=None):
        r = (client or self.pc).post('/api/chats/', {'venue': (venue or self.venue).id}, format='json')
        return r

    def say(self, client, cid, text):
        return client.post(f'/api/chats/{cid}/messages/', {'text': text}, format='json')

    def test_player_starts_one_conversation_per_venue(self):
        a = self.start()
        b = self.start()
        self.assertEqual((a.status_code, b.status_code), (201, 201))
        self.assertEqual(a.data['id'], b.data['id'])
        self.assertEqual(Conversation.objects.count(), 1)
        other = self.make_venue(self.owner2, 'Вторая арена')
        self.assertNotEqual(self.start(venue=other).data['id'], a.data['id'])

    def test_owner_cannot_start_and_hidden_venue_is_unavailable(self):
        self.assertEqual(self.start(self.oc).status_code, 403)
        Venue.objects.filter(id=self.venue.id).update(is_active=False)
        self.assertEqual(self.start().status_code, 404)
        self.assertEqual(self.pc.post('/api/chats/', {'venue': 99999}, format='json').status_code, 404)

    def test_messages_go_both_ways_and_list_shows_them(self):
        cid = self.start().data['id']
        self.assertEqual(self.say(self.pc, cid, 'Здравствуйте! Можно позвонить?').status_code, 201)
        self.assertEqual(self.say(self.oc, cid, 'Да, конечно').status_code, 201)
        msgs = self.pc.get(f'/api/chats/{cid}/messages/').data['messages']
        self.assertEqual([m['text'] for m in msgs], ['Здравствуйте! Можно позвонить?', 'Да, конечно'])
        self.assertEqual([m['mine'] for m in msgs], [True, False])
        msgs_owner = self.oc.get(f'/api/chats/{cid}/messages/').data['messages']
        self.assertEqual([m['mine'] for m in msgs_owner], [False, True])

    def test_list_titles_and_unread_counters(self):
        cid = self.start().data['id']
        self.assertEqual(self.pc.get('/api/chats/').data, [])      # пустая беседа не показывается
        self.say(self.pc, cid, 'Привет')
        self.say(self.pc, cid, 'Есть свободное время?')
        owner_list = self.oc.get('/api/chats/').data
        self.assertEqual(len(owner_list), 1)
        self.assertEqual(owner_list[0]['title'], 'Игрок')           # владелец видит имя игрока
        self.assertEqual(owner_list[0]['unread'], 2)
        self.assertEqual(owner_list[0]['last_text'], 'Есть свободное время?')
        player_list = self.pc.get('/api/chats/').data
        self.assertEqual(player_list[0]['title'], self.venue.name)  # игрок видит площадку
        self.assertEqual(player_list[0]['unread'], 0)
        self.assertTrue(player_list[0]['last_mine'])

    def test_opening_conversation_marks_messages_read(self):
        cid = self.start().data['id']
        self.say(self.pc, cid, 'Привет')
        self.oc.get(f'/api/chats/{cid}/messages/')
        self.assertEqual(self.oc.get('/api/chats/').data[0]['unread'], 0)
        self.say(self.oc, cid, 'Здравствуйте')
        self.assertEqual(self.pc.get('/api/chats/').data[0]['unread'], 1)
        self.pc.get(f'/api/chats/{cid}/messages/')
        self.assertEqual(self.pc.get('/api/chats/').data[0]['unread'], 0)
        self.assertEqual(Message.objects.filter(is_read=False).count(), 0)

    def test_after_parameter_returns_only_new_messages(self):
        cid = self.start().data['id']
        first = self.say(self.pc, cid, 'один').data['id']
        self.say(self.pc, cid, 'два')
        new = self.oc.get(f'/api/chats/{cid}/messages/?after={first}').data['messages']
        self.assertEqual([m['text'] for m in new], ['два'])
        self.assertEqual(self.oc.get(f'/api/chats/{cid}/messages/?after=abc').status_code, 200)

    def test_strangers_cannot_read_or_write(self):
        cid = self.start().data['id']
        self.say(self.pc, cid, 'Секрет')
        for client in (self.pc2, self.oc2):
            self.assertEqual(client.get(f'/api/chats/{cid}/messages/').status_code, 404)
            self.assertEqual(self.say(client, cid, 'Взлом').status_code, 404)
            self.assertEqual(client.get('/api/chats/').data, [])
        self.assertEqual(Message.objects.count(), 1)

    def test_text_validation(self):
        cid = self.start().data['id']
        self.assertEqual(self.say(self.pc, cid, '   ').status_code, 400)
        self.assertEqual(self.say(self.pc, cid, 'я' * 1001).status_code, 400)
        self.assertEqual(self.say(self.pc, cid, 'я' * 1000).status_code, 201)
        self.assertEqual(self.say(self.pc, cid, '  привет  ').data['text'], 'привет')

    def test_deleting_venue_deletes_conversation(self):
        cid = self.start().data['id']
        self.say(self.pc, cid, 'Привет')
        self.assertEqual(self.oc.delete(f'/api/owner/venues/{self.venue.id}/').status_code, 204)
        self.assertEqual(Conversation.objects.count(), 0)
        self.assertEqual(Message.objects.count(), 0)


class AmenitiesTests(BaseTest):

    def payload(self, **kw):
        data = {'sport': 'Теннис', 'name': 'Корт', 'address': 'ул. Новая, 5', 'price': 800,
                'surface': 'Хард', 'capacity': '2–4', 'open_hour': 9, 'close_hour': 21}
        data.update(kw)
        return data

    def test_amenities_are_saved_and_returned_in_catalog(self):
        r = self.oc.post('/api/owner/venues/', self.payload(amenities=['shower', 'parking']), format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['amenities'], ['parking', 'shower'])      # порядок как в списке удобств
        listed = [v for v in self.pc.get('/api/venues/').data if v['id'] == r.data['id']][0]
        self.assertEqual(listed['amenities'], ['parking', 'shower'])

    def test_duplicates_are_removed_and_default_is_empty(self):
        r = self.oc.post('/api/owner/venues/', self.payload(amenities=['wifi', 'wifi', 'cafe']), format='json')
        self.assertEqual(r.data['amenities'], ['cafe', 'wifi'])
        r = self.oc.post('/api/owner/venues/', self.payload(), format='json')
        self.assertEqual(r.data['amenities'], [])

    def test_unknown_amenity_is_rejected(self):
        r = self.oc.post('/api/owner/venues/', self.payload(amenities=['sauna']), format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Venue.objects.filter(name='Корт').count(), 0)

    def test_amenities_can_be_edited(self):
        vid = self.oc.post('/api/owner/venues/', self.payload(amenities=['wifi']), format='json').data['id']
        r = self.oc.patch(f'/api/owner/venues/{vid}/', {'amenities': ['lighting', 'lockers']}, format='json')
        self.assertEqual(r.data['amenities'], ['lockers', 'lighting'])
        r = self.oc.patch(f'/api/owner/venues/{vid}/', {'price': 900}, format='json')
        self.assertEqual(r.data['amenities'], ['lockers', 'lighting'])     # другие правки удобства не трогают


class GuestBrowseTests(BaseTest):
    """Гость без входа может смотреть площадки и слоты, но не бронировать."""

    def test_guest_sees_venues_and_slots(self):
        guest = APIClient()
        r = guest.get('/api/venues/')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json())
        self.assertFalse(r.json()[0]['is_favorite'])
        r = guest.get(f'/api/venues/{self.venue.id}/slots/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(guest.get('/api/tournaments/').status_code, 200)

    def test_guest_cannot_book_or_open_private_data(self):
        guest = APIClient()
        self.assertEqual(guest.post('/api/bookings/', {}, format='json').status_code, 401)
        self.assertEqual(guest.get('/api/bookings/').status_code, 401)
        self.assertEqual(guest.get('/api/notifications/').status_code, 401)
