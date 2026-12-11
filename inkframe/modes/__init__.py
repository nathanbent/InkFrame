from .calendar_mode import CalendarMode
from .potd import PotdMode
from .slideshow import SlideshowMode
from .today import TodayMode
from .weather import WeatherMode

MODES = {m.name: m for m in (WeatherMode, SlideshowMode, PotdMode, CalendarMode, TodayMode)}
