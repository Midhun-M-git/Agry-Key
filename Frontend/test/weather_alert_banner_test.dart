import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:agrikey/models/weather.dart';
import 'package:agrikey/widgets/weather_alert_banner.dart';

void main() {
  final forecastTime = DateTime.parse('2026-12-15T15:00:00+05:30');
  WeatherData sampleWeather({
    double temperature = 32,
    double? feelsLike,
    List<ForecastDay> forecast = const [],
    List<WeatherAlert> officialAlerts = const [],
  }) {
    return WeatherData(
      updatedAt: forecastTime,
      district: 'Palakkad',
      state: 'Kerala',
      temperature: temperature,
      feelsLike: feelsLike,
      condition: 'Clear',
      humidity: 50,
      windSpeedKmH: 10,
      forecast: forecast,
      officialAlerts: officialAlerts,
    );
  }

  test(
      'priority selects RED > HEAT_STROKE > ORANGE > YELLOW and drops expired CAP alerts',
      () {
    final now = DateTime.parse('2026-12-15T15:00:00+05:30');
    final expiredRed = WeatherAlert(
      level: WeatherAlertLevel.red,
      event: 'Rain',
      headlineEn: 'Expired red alert',
      expires: '2026-12-15T10:00:00+05:30',
    );
    final activeOrange = WeatherAlert(
      level: WeatherAlertLevel.orange,
      event: 'Rain',
      headlineEn: 'Active orange alert for Palakkad',
      headlineMl: 'പാലക്കാട് ഓറഞ്ച് അലർട്ട്',
      expires: '2026-12-15T19:00:00+05:30',
    );

    final resolvedOrange = resolveHighestWeatherAlert(
      sampleWeather(
        officialAlerts: [expiredRed, activeOrange],
        forecast: [
          ForecastDay(
            date: '2026-12-15',
            minTemp: 24,
            maxTemp: 36,
            precipitationMm: 60,
            condition: 'Rain',
          ),
        ],
      ),
      ml: false,
      now: now,
    );
    expect(resolvedOrange?.level, WeatherAlertLevel.orange);
    expect(resolvedOrange?.isOfficial, isTrue);
    expect(resolvedOrange?.message, 'Active orange alert for Palakkad');

    final resolvedHeat = resolveHighestWeatherAlert(
      sampleWeather(feelsLike: 43, officialAlerts: [activeOrange]),
      ml: true,
      now: now,
    );
    expect(resolvedHeat?.level, WeatherAlertLevel.heatStroke);
    expect(resolvedHeat?.guidance, contains('11 AM–3 PM'));
  });

  test('IMD rainfall thresholds map 204.5mm to RED and 115.6mm to ORANGE', () {
    final red = resolveHighestWeatherAlert(
      sampleWeather(forecast: [
        ForecastDay(
          date: '2026-12-15',
          minTemp: 24,
          maxTemp: 29,
          precipitationMm: 210,
          condition: 'Rain',
        ),
      ]),
      ml: false,
      now: forecastTime,
    );
    expect(red?.level, WeatherAlertLevel.red);

    final orange = resolveHighestWeatherAlert(
      sampleWeather(forecast: [
        ForecastDay(
          date: '2026-12-15',
          minTemp: 24,
          maxTemp: 29,
          precipitationMm: 120,
          condition: 'Rain',
        ),
      ]),
      ml: false,
      now: forecastTime,
    );
    expect(orange?.level, WeatherAlertLevel.orange);
  });

  test('forecast and voice name the farm day and ignore old or invalid data',
      () {
    ForecastDay day(String date, double mm) => ForecastDay(
        date: date,
        minTemp: 20,
        maxTemp: 28,
        precipitationMm: mm,
        condition: 'Rain');
    final data = sampleWeather(forecast: [
      day('2026-12-14', 220),
      day('2026-12-16', 60),
      day('2026-12-22', 230),
      day('invalid', 240),
    ]);
    for (final ml in [true, false]) {
      final result =
          resolveHighestWeatherAlert(data, ml: ml, now: forecastTime)!;
      expect(result.spokenText, contains(ml ? 'നാളെ' : 'Tomorrow'));
      expect(result.spokenText, contains('16/12'));
      expect(result.level, WeatherAlertLevel.yellow);
    }
    expect(
        resolveHighestWeatherAlert(data,
            ml: false, now: forecastTime.add(const Duration(hours: 4))),
        isNull);
  });

  test('scaffoldTintForAlert changes canvas tint for severe alerts', () {
    expect(
        scaffoldTintForAlert(WeatherAlertLevel.red), const Color(0xFFFEF2F2));
    expect(scaffoldTintForAlert(WeatherAlertLevel.orange),
        const Color(0xFFFFF7ED));
    expect(scaffoldTintForAlert(WeatherAlertLevel.heatStroke),
        const Color(0xFFFFF5EB));
    expect(
        scaffoldTintForAlert(WeatherAlertLevel.none), const Color(0xFFF5FAF5));
  });

  testWidgets(
      'WeatherAlertBanner renders RED, HEAT_STROKE, and Malayalam labels',
      (tester) async {
    var tappedListen = false;
    final alert = resolveHighestWeatherAlert(
      sampleWeather(
        temperature: 41,
        officialAlerts: const [
          WeatherAlert(
            level: WeatherAlertLevel.red,
            event: 'Extremely Heavy Rain',
            headlineEn: 'Red alert for Palakkad',
            headlineMl: 'പാലക്കാട് റെഡ് അലർട്ട്',
          ),
        ],
      ),
      ml: true,
    )!;

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: WeatherAlertBanner(
            alert: alert,
            ml: true,
            onTap: () {},
            onListen: () => tappedListen = true,
          ),
        ),
      ),
    );

    expect(find.text('റെഡ് അലർട്ട് · ഔദ്യോഗികം'), findsOneWidget);
    expect(find.text('പാലക്കാട് റെഡ് അലർട്ട്'), findsOneWidget);
    await tester.tap(find.byIcon(Icons.volume_up_rounded));
    expect(tappedListen, isTrue);
  });
}
