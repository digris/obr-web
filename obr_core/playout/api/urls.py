from django.urls import path

from . import views

app_name = "playout"
urlpatterns = [
    path("schedule/", views.ScheduleView.as_view()),
    path("schedule-v2/", views.ScheduleV2View.as_view()),
]
