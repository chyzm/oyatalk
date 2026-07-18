from django.urls import re_path
from dashboard import consumers

websocket_urlpatterns = [
    re_path(r"^ws/doctor/queue/$", consumers.DoctorQueueConsumer.as_asgi()),
]
