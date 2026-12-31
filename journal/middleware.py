from django.utils import timezone

from .models import Profile


class UserTimezoneMiddleware:
    """
    Use the signed-in user's own time zone for the request.

    The server runs in UTC, so without this "today" rolls over in the early
    evening in the US and a night-time journal entry lands on tomorrow's date.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            profile, _ = Profile.objects.get_or_create(user=request.user)
            timezone.activate(profile.tzinfo)
        else:
            timezone.deactivate()
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()
