from django.urls import path

from . import views

urlpatterns = [
    path('auth/register/', views.register),
    path('auth/login/', views.login),
    path('auth/me/', views.me),

    path('venues/', views.venues_list),
    path('venues/<int:venue_id>/slots/', views.venue_slots),
    path('venues/<int:venue_id>/favorite/', views.favorite_toggle),
    path('venues/<int:venue_id>/photo/', views.venue_photo),

    path('bookings/', views.booking_list_create),
    path('bookings/<int:booking_id>/cancel/', views.booking_cancel),

    path('notifications/', views.notifications),
    path('notifications/read/', views.notifications_read),

    path('chats/', views.chats),
    path('chats/<int:conversation_id>/messages/', views.chat_messages),

    path('tournaments/', views.tournaments_list),
    path('tournaments/<int:tournament_id>/', views.tournament_detail),
    path('tournaments/<int:tournament_id>/photo/', views.tournament_photo),
    path('tournaments/<int:tournament_id>/join/', views.tournament_join),
    path('tournaments/<int:tournament_id>/leave/', views.tournament_leave),

    path('owner/tournaments/', views.owner_tournaments),
    path('owner/tournaments/<int:tournament_id>/cancel/', views.owner_tournament_cancel),
    path('owner/tournaments/<int:tournament_id>/photo/', views.owner_tournament_photo),

    path('owner/stats/', views.owner_stats),
    path('owner/venues/', views.owner_venues),
    path('owner/venues/<int:venue_id>/', views.owner_venue_detail),
    path('owner/venues/<int:venue_id>/block/', views.owner_block_slot),
    path('owner/venues/<int:venue_id>/photo/', views.owner_venue_photo),
]
