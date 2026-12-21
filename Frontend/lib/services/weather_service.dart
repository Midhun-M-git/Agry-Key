import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import '../core/api_config.dart';
import '../core/app_state.dart';
import '../models/weather.dart';
import '../utils/http_json.dart';

class WeatherService {
  static WeatherData? _lastCachedWeather;

  static WeatherData? get cachedWeather => _lastCachedWeather;

  static DateTime? observationTime(
      Object? raw, int? offsetSeconds, DateTime now) {
    if (raw is! String ||
        !RegExp(r'^\d{4}-\d{2}-\d{2}T([01]\d|2[0-3]):[0-5]\d').hasMatch(raw)) {
      return null;
    }
    final date = DateTime.tryParse('${raw.substring(0, 10)}T00:00:00Z');
    if (date == null ||
        !date.toIso8601String().startsWith(raw.substring(0, 10))) {
      return null;
    }
    final zoned = RegExp(r'(Z|[+-]\d{2}:?\d{2})$').hasMatch(raw);
    final time = zoned
        ? DateTime.tryParse(raw)
        : DateTime.tryParse('${raw}Z')
            ?.subtract(Duration(seconds: offsetSeconds ?? 19800));
    if (time == null) return null;
    final age = now.difference(time);
    if (age < const Duration(minutes: -15) || age > const Duration(hours: 3)) {
      return null;
    }
    return time.toLocal();
  }

  /// Fetches real-time weather from backend or Open-Meteo.
  /// Strictly fails closed: Returns null if weather cannot be fetched. Never fabricates values.
  static Future<WeatherData?> fetchWeather({double? lat, double? lng}) async {
    final farm = AppState.activeFarm;
    final latitude = lat ?? (lng == null ? farm.latitude : 0.0);
    final longitude = lng ?? (lat == null ? farm.longitude : 0.0);
    if (latitude == 0 || longitude == 0) return null;
    final isFarm = latitude == farm.latitude && longitude == farm.longitude;
    final effectiveDistrict = isFarm ? farm.district : '';
    final effectiveState = isFarm ? farm.state : '';

    // Kick off official NDMA SACHET / IMD-SDMA CAP alert lookup in parallel (never blocks weather).
    final officialAlertsFuture = effectiveDistrict.isNotEmpty
        ? fetchOfficialAlerts(
            state: effectiveState.isNotEmpty ? effectiveState : 'Kerala',
            district: effectiveDistrict,
          )
        : Future.value(const <WeatherAlert>[]);

    // 1. Try Backend Proxy
    try {
      final uri = Uri.parse(
        '${ApiConfig.baseUrl}/api/v1/weather?lat=$latitude&lng=$longitude',
      );
      final response = await http.get(uri).timeout(const Duration(seconds: 5));

      if (response.statusCode == 200) {
        final data = decodeJsonUtf8(response) as Map<String, dynamic>;
        final status = data['status'] as String? ?? '';
        final isLive = data['is_live'] as bool? ?? false;
        final current = data['current'] as Map<String, dynamic>?;

        if (status != 'unavailable' && current != null && isLive) {
          final tempVal = (current['temperature_c'] as num?)?.toDouble();
          final humidVal = (current['humidity_percent'] as num?)?.toInt();
          final windVal = (current['wind_speed_kmh'] as num?)?.toDouble();
          final rainVal = (current['precipitation_mm'] as num?)?.toDouble();
          final rawForecast = data['forecast'] as List<dynamic>? ?? [];

          final observed = observationTime(data['timestamp'],
              (data['utc_offset_seconds'] as num?)?.toInt(), DateTime.now());
          if (observed != null &&
              tempVal != null &&
              tempVal.isFinite &&
              humidVal != null &&
              humidVal >= 0 &&
              humidVal <= 100 &&
              windVal != null &&
              windVal.isFinite &&
              windVal >= 0 &&
              rainVal != null &&
              rainVal.isFinite &&
              rainVal >= 0 &&
              current['weather_code'] is num) {
            final forecastList = rawForecast
                .where((f) =>
                    f is Map &&
                    f['date'] != null &&
                    ['temperature_min_c', 'temperature_max_c', 'weather_code']
                        .every((k) => f[k] is num))
                .map((f) {
              final item = f as Map<String, dynamic>;
              return ForecastDay(
                precipitationMm: (item['precipitation_mm'] as num?)?.toDouble(),
                date: item['date'] as String? ?? '',
                minTemp: (item['temperature_min_c'] as num?)?.toDouble() ?? 0.0,
                maxTemp: (item['temperature_max_c'] as num?)?.toDouble() ?? 0.0,
                condition: _mapWeatherCode(item['weather_code'] as int? ?? 0),
                rainfallProbability:
                    (item['precipitation_probability_percent'] as num?)
                        ?.toDouble(),
              );
            }).toList();

            final weatherData = WeatherData(
              latitude: latitude,
              longitude: longitude,
              feelsLike: (current['apparent_temperature'] as num?)?.toDouble(),
              elevation: (data['elevation'] as num?)?.toDouble(),
              utcOffsetSeconds: (data['utc_offset_seconds'] as num?)?.toInt(),
              isDay: current['is_day'] is num ? current['is_day'] == 1 : null,
              district: effectiveDistrict.isNotEmpty
                  ? effectiveDistrict
                  : 'Local Farm',
              state: effectiveState.isNotEmpty ? effectiveState : '',
              temperature: tempVal,
              condition: _mapWeatherCode(current['weather_code'] as int? ?? 0),
              humidity: humidVal,
              windSpeedKmH: windVal,
              rainfallMm: rainVal,
              topsoilMoistureM3M3:
                  (current['soil_moisture_0_to_1cm_m3_m3'] as num?)?.toDouble(),
              forecast: forecastList,
              officialAlerts: await officialAlertsFuture,
              updatedAt: observed,
            );

            _lastCachedWeather = weatherData;
            return weatherData;
          }
        }
      }
    } catch (e) {
      debugPrint('[WeatherService] Backend weather error: $e');
    }

    // 2. Direct Open-Meteo Live API Fallback
    try {
      final directUri = Uri.parse(
        'https://api.open-meteo.com/v1/forecast?latitude=$latitude&longitude=$longitude'
        '&current=temperature_2m,apparent_temperature,is_day,relative_humidity_2m,wind_speed_10m,precipitation,weather_code'
        '&hourly=soil_moisture_0_to_1cm'
        '&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,weather_code'
        '&timezone=auto&forecast_days=7',
      );
      final directResp =
          await http.get(directUri).timeout(const Duration(seconds: 12));
      if (directResp.statusCode == 200) {
        final data = decodeJsonUtf8(directResp) as Map<String, dynamic>;
        final current = data['current'] as Map<String, dynamic>?;
        final daily = data['daily'] as Map<String, dynamic>? ?? {};

        if (current != null) {
          final tempVal = (current['temperature_2m'] as num?)?.toDouble();
          final humidVal = (current['relative_humidity_2m'] as num?)?.toInt();
          final windVal = (current['wind_speed_10m'] as num?)?.toDouble();
          final rainVal = (current['precipitation'] as num?)?.toDouble();
          final hourly = data['hourly'] as Map<String, dynamic>? ?? {};
          final hourlyTimes = hourly['time'] as List<dynamic>? ?? [];
          final hourlyMoisture =
              hourly['soil_moisture_0_to_1cm'] as List<dynamic>? ?? [];
          final currentTime = current['time']?.toString();
          final moistureIndex = currentTime == null
              ? -1
              : hourlyTimes.indexWhere(
                  (t) => t.toString().startsWith(currentTime.split(':').first));
          final topsoilMoisture =
              moistureIndex >= 0 && moistureIndex < hourlyMoisture.length
                  ? (hourlyMoisture[moistureIndex] as num?)?.toDouble()
                  : null;
          final wCode = (current['weather_code'] as num?)?.toInt() ?? 0;

          final observed = observationTime(current['time'],
              (data['utc_offset_seconds'] as num?)?.toInt(), DateTime.now());
          if (observed != null &&
              tempVal != null &&
              tempVal.isFinite &&
              humidVal != null &&
              humidVal >= 0 &&
              humidVal <= 100 &&
              windVal != null &&
              windVal.isFinite &&
              windVal >= 0 &&
              rainVal != null &&
              rainVal.isFinite &&
              rainVal >= 0 &&
              current['weather_code'] is num) {
            final times = (daily['time'] as List<dynamic>? ?? []);
            final maxTemps =
                (daily['temperature_2m_max'] as List<dynamic>? ?? []);
            final minTemps =
                (daily['temperature_2m_min'] as List<dynamic>? ?? []);
            final dailyCodes = (daily['weather_code'] as List<dynamic>? ?? []);
            final rainTotals = daily['precipitation_sum'] as List? ?? const [];
            final dailyProbs =
                (daily['precipitation_probability_max'] as List<dynamic>? ??
                    []);

            final forecastList = <ForecastDay>[];
            for (int i = 0; i < times.length; i++) {
              if ([minTemps, maxTemps, dailyCodes]
                  .any((list) => i >= list.length || list[i] is! num)) {
                continue;
              }
              forecastList.add(ForecastDay(
                precipitationMm: i < rainTotals.length
                    ? (rainTotals[i] as num?)?.toDouble()
                    : null,
                date: times[i].toString(),
                minTemp: (minTemps.length > i ? minTemps[i] as num? : null)
                        ?.toDouble() ??
                    0.0,
                maxTemp: (maxTemps.length > i ? maxTemps[i] as num? : null)
                        ?.toDouble() ??
                    0.0,
                condition: _mapWeatherCode(
                    (dailyCodes.length > i ? dailyCodes[i] as num? : null)
                            ?.toInt() ??
                        0),
                rainfallProbability:
                    i < dailyProbs.length && dailyProbs[i] is num
                        ? (dailyProbs[i] as num).toDouble()
                        : null,
              ));
            }

            final weatherData = WeatherData(
              latitude: latitude,
              longitude: longitude,
              feelsLike: (current['apparent_temperature'] as num?)?.toDouble(),
              elevation: (data['elevation'] as num?)?.toDouble(),
              utcOffsetSeconds: (data['utc_offset_seconds'] as num?)?.toInt(),
              isDay: current['is_day'] is num ? current['is_day'] == 1 : null,
              district: effectiveDistrict.isNotEmpty
                  ? effectiveDistrict
                  : 'Local Farm',
              state: effectiveState.isNotEmpty ? effectiveState : '',
              temperature: tempVal,
              condition: _mapWeatherCode(wCode),
              humidity: humidVal,
              windSpeedKmH: windVal,
              rainfallMm: rainVal,
              topsoilMoistureM3M3: topsoilMoisture,
              forecast: forecastList,
              officialAlerts: await officialAlertsFuture,
              updatedAt: observed,
            );

            _lastCachedWeather = weatherData;
            return weatherData;
          }
        }
      }
    } catch (e) {
      debugPrint('[WeatherService] Open-Meteo direct error: $e');
    }

    // Strict Fail-Closed: Return null when weather data is unavailable.
    return null;
  }

  /// Fetches active official NDMA SACHET / IMD-SDMA CAP 1.2 alerts via backend.
  /// Strictly fails closed: returns an empty list on error or unavailability.
  static Future<List<WeatherAlert>> fetchOfficialAlerts({
    required String state,
    required String district,
  }) async {
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/weather/alerts')
          .replace(queryParameters: {
        'state': state.trim().isNotEmpty ? state.trim() : 'Kerala',
        'district': district.trim(),
      });
      final response = await http.get(uri).timeout(const Duration(seconds: 4));
      if (response.statusCode != 200) return const [];
      final data = decodeJsonUtf8(response) as Map<String, dynamic>;
      if (data['status'] != 'available') return const [];
      final raw = data['alerts'] as List<dynamic>? ?? const [];
      return raw
          .whereType<Map<String, dynamic>>()
          .map(WeatherAlert.fromJson)
          .where((a) => a.level != WeatherAlertLevel.none)
          .toList();
    } catch (e) {
      debugPrint('[WeatherService] Official CAP alerts error: $e');
      return const [];
    }
  }

  static String _mapWeatherCode(int code) {
    if (code == 0) return 'Clear Sky';
    if (code == 1) return 'Mainly Clear';
    if (code == 2) return 'Partly Cloudy';
    if (code == 3) return 'Overcast';
    if (code <= 48) return 'Foggy';
    if (code <= 55) return 'Drizzle';
    if (code <= 67) return 'Rain';
    if (code <= 77 || code == 85 || code == 86) return 'Snow';
    if (code <= 82) return 'Rain Showers';
    if (code <= 99) return 'Thunderstorm';
    return 'Unknown';
  }
}
