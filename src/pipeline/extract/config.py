MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
WEATHER_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"

MARINE_VARS = [
    "wave_height", "swell_wave_height", "swell_wave_direction",
    "swell_wave_period", "sea_level_height_msl",
    "wave_period", "wind_wave_height", "wind_wave_period",
    "wind_wave_direction", "wave_height_previous_day1",
]

WEATHER_VARS = [
    "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m",
    "wind_speed_10m_previous_day1", "wind_direction_10m_previous_day1",
]

# Columns that must not be completely empty (quality check 4).
# The previous_day1 columns are left out because their archive starts in Nov 2025.
CORE_MARINE = [
    "wave_height", "swell_wave_height", "swell_wave_direction",
    "swell_wave_period", "sea_level_height_msl",
]
CORE_WEATHER = ["wind_speed_10m", "wind_direction_10m", "wind_gusts_10m"]

ULUWATU_LAT_LONG = (-8.85, 115.05)