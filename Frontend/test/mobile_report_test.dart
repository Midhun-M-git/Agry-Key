import 'dart:convert';
import 'package:agrikey/core/app_state.dart';
import 'package:agrikey/l10n/app_localizations.dart';
import 'package:agrikey/screens/market_screen.dart';
import 'package:agrikey/services/market_service.dart';
import 'package:agrikey/services/tts_service.dart';
import 'package:agrikey/widgets/farm_voice.dart';
import 'package:agrikey/widgets/market_directory.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final date =
      MarketPrice.indiaTime(DateTime.now()).toIso8601String().split('T').first;
  setUp(() {
    SharedPreferences.setMockInitialValues({});
  });
  testWidgets(
      'a cold directory keeps saved districts visible then accepts a 74 second response',
      (tester) async {
    http.Response data(String name) => http.Response(
        jsonEncode({
          'districts': [
            {
              'district': name,
              'state': 'Kerala',
              'latest': date,
              'markets': 2,
              'commodities': 4
            }
          ]
        }),
        200);
    await http.runWithClient(const MarketService().directory,
        () => MockClient((r) async => data('Kottayam')));
    final slow = MockClient((r) async {
      await Future<void>.delayed(const Duration(seconds: 74));
      return data('Palakkad');
    });
    await http.runWithClient(() async {
      await tester
          .pumpWidget(const MaterialApp(home: MarketDirectory(ml: false)));
      await tester.pump();
      await tester.pump(const Duration(seconds: 12));
      expect(find.text('Kottayam, Kerala'), findsOneWidget);
      expect(find.textContaining('Saved list'), findsOneWidget);
      await tester.pump(const Duration(seconds: 63));
      await tester.pumpAndSettle();
      expect(find.text('Palakkad, Kerala'), findsOneWidget);
      expect(find.textContaining('Saved list'), findsNothing);
    }, () => slow);
  });

  test('overlapping district loads share a request, then permit a new refresh',
      () async {
    const service = MarketService();
    final calls = <Map<String, String>>[];
    await http.runWithClient(() async {
      Future<List<MarketPrice>> prices(String district, [String crop = '']) =>
          service.fetchMandiPrices(district, crop, state: 'Kerala');
      await Future.wait(
          [prices('Palakkad'), prices('Palakkad'), prices('Kollam')]);
      expect(calls, hasLength(2));
      expect(calls.every((q) => q['recent_only'] == 'true'), isTrue);
      await prices('Palakkad');
      await prices('Palakkad', 'Banana');
      expect(calls, hasLength(4));
      expect(calls.last.containsKey('recent_only'), isFalse);
    },
        () => MockClient((r) async {
              calls.add(r.url.queryParameters);
              return http.Response('[]', 200);
            }));
  });

  for (final embedded in [true, false]) {
    testWidgets(
        'offline report uses the displayed district, embedded=$embedded',
        (tester) async {
      final old = AppState.activeFarm;
      final muted = TTSService.isMuted;
      addTearDown(() {
        AppState.activeFarm = old;
        TTSService.isMuted = muted;
      });
      AppState.activeFarm =
          const LocationState(state: 'Kerala', district: 'Thrissur');
      TTSService.isMuted = true;
      final place = embedded ? 'Thrissur' : 'Palakkad';
      await DistrictPriceCache.write('Kerala', place, [
        {
          'crop': 'Banana',
          'mandi': 'Town',
          'price': 3100,
          'unit': 'quintal',
          'state': 'Kerala',
          'district': place,
          'official_source': 'AGMARKNET',
          'validation_status': 'VALID',
          'observation_date': date
        }
      ]);
      await tester.pumpWidget(ProviderScope(
          child: MaterialApp(
              localizationsDelegates: const [AppLocalizations.delegate],
              supportedLocales: AppLocalizations.supportedLocales,
              home: MarketScreen(
                  embedded: embedded,
                  report: embedded
                      ? null
                      : ReportingDistrict('Kerala', place, date, 1, 1)))));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('daily-market-report')), findsOneWidget);
      if (embedded) {
        expect(find.byKey(const Key('national-directory')).hitTestable(),
            findsOneWidget);
      }
      await tester.tap(find.byKey(const Key('market-talk-offline')));
      await tester.pumpAndSettle();
      final voice = tester.widget<FarmVoice>(find.byType(FarmVoice));
      expect(voice.offline, isTrue);
      expect(voice.place, place);
      expect(voice.caption, contains('Banana'));
      expect(voice.caption, contains(date));
      expect(AppState.activeFarm.district, 'Thrissur');
      await tester.pumpWidget(const SizedBox());
    });
  }
}
