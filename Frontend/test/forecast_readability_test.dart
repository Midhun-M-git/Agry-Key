import 'package:agrikey/models/weather.dart';
import 'package:agrikey/screens/weather_screen.dart';
import 'package:agrikey/l10n/app_localizations.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:agrikey/services/weather_service.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  for (final language in ['en', 'ml']) {
    testWidgets('weather screen labels rain chance and amount in $language',
        (tester) async {
      final time = DateTime.now().toUtc();
      final date = time
          .add(const Duration(hours: 5, minutes: 30))
          .toIso8601String()
          .split('T')
          .first;
      final data = WeatherData(
          latitude: 0,
          longitude: 0,
          district: 'Palakkad',
          state: 'Kerala',
          temperature: 26,
          condition: 'Rain',
          humidity: 70,
          windSpeedKmH: 6,
          updatedAt: time,
          forecast: [
            ForecastDay(
                date: date,
                minTemp: 23,
                maxTemp: 31,
                condition: 'Rain',
                rainfallProbability: 60,
                precipitationMm: 12)
          ]);
      await tester.pumpWidget(ProviderScope(
          child: MaterialApp(
              locale: Locale(language),
              supportedLocales: AppLocalizations.supportedLocales,
              localizationsDelegates: const [
                AppLocalizations.delegate,
                ...GlobalMaterialLocalizations.delegates
              ],
              home: WeatherScreen(initial: data))));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      expect(find.textContaining(language == 'ml' ? 'ഇന്ന്' : 'Today'),
          findsWidgets);
      expect(
          find.textContaining(
              language == 'ml' ? 'മഴയ്ക്ക് 60% സാധ്യത' : 'Chance of rain 60%'),
          findsOneWidget);
      expect(find.textContaining(language == 'ml' ? '12.0 മി.മീ.' : '12.0 mm'),
          findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump(const Duration(seconds: 1));
    });
  }
  final now = DateTime.utc(2026, 12, 31, 18, 35);
  test('model timestamp is converted using farm timezone and checked for age',
      () {
    for (final iso in [
      '2027-01-01T00:05',
      '2027-01-01T00:05:00+05:30',
      '2026-12-31T18:35Z'
    ]) {
      expect(WeatherService.observationTime(iso, 19800, now)?.toUtc(), now);
    }
    for (final invalid in [
      null,
      '2027-01-01T01:00',
      '2026-12-31T12:00',
      '2026-12-32T00:05',
      'bad'
    ]) {
      expect(WeatherService.observationTime(invalid, 19800, now), isNull);
    }
  });
  test(
      'missing rain and bad temperatures cannot become a dry or freezing forecast',
      () {
    final data = WeatherData.fromJson({
      'updated_at': now.toIso8601String(),
      'forecast': [
        {'date': '2027-01-02', 'max_temp': 31},
        {'date': '2027-01-03', 'max_temp': 25, 'min_temp': 30},
        {
          'date': '2027-01-01',
          'min_temp': 21,
          'max_temp': 32,
          'rainfall_probability': 120,
          'precipitation_mm': -5
        },
        {'date': '2026-12-31', 'min_temp': 21, 'max_temp': 32},
      ],
    });
    final day = data.upcoming(now).single;
    expect(data.dayLabel(day, false, now), 'Today (1/1)');
    expect(day.rainSummary(false), 'Rain forecast unavailable');
    expect(day.rainSummary(true), isNot(contains('0%')));
    final dry = ForecastDay(
        date: '2027-01-01',
        minTemp: 20,
        maxTemp: 30,
        condition: 'Clear',
        rainfallProbability: 0,
        precipitationMm: 0);
    expect(dry.rainSummary(false), contains('Chance of rain 0%'));
    expect(dry.rainSummary(false), contains('Expected rain 0.0 mm'));
  });
}
