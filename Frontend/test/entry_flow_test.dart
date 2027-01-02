import 'package:agrikey/services/guest_plot.dart';
import 'package:agrikey/services/farm_map_draft_service.dart';
import 'package:latlong2/latlong.dart';
import 'package:agrikey/core/app_state.dart';
import 'package:agrikey/screens/easy_farm.dart';
import 'package:agrikey/models/weather.dart';
import 'package:agrikey/services/token_service.dart';
import 'package:agrikey/widgets/crop_options.dart';
import 'package:agrikey/screens/language_selection_screen.dart';
import 'package:agrikey/services/market_service.dart';
import 'package:agrikey/utils/localization.dart';
import 'package:agrikey/screens/settings_screen.dart';
import 'package:agrikey/screens/otp_screen.dart';
import 'package:agrikey/screens/theme_selection_screen.dart';
import 'package:agrikey/core/app_theme.dart';
import 'package:agrikey/l10n/app_localizations.dart';
import 'package:agrikey/screens/login_screen.dart';
import 'package:agrikey/screens/market_screen.dart';
import 'package:agrikey/screens/role_selection_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  Future<void> show(WidgetTester tester, Widget screen,
      {double scale = 2}) async {
    SharedPreferences.setMockInitialValues({});
    L10n.setActiveLocale('en');
    tester.view.physicalSize = const Size(320, 568);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(ProviderScope(
        child: MaterialApp(
            theme: AppTheme.lightTheme,
            localizationsDelegates: const [
              AppLocalizations.delegate,
              GlobalMaterialLocalizations.delegate,
              GlobalWidgetsLocalizations.delegate,
              GlobalCupertinoLocalizations.delegate
            ],
            home: MediaQuery(
                data: MediaQueryData(
                    size: const Size(320, 568),
                    textScaler: TextScaler.linear(scale)),
                child: screen))));
    await tester.pump();
  }

  testWidgets('appearance choice persists and closes the picker',
      (tester) async {
    final previous = AppState.selectedTheme;
    addTearDown(() => AppState.selectedTheme = previous);
    await show(tester, const SettingsScreen(), scale: 1);
    await tester.ensureVisible(find.byIcon(Icons.palette_outlined));
    await tester.tap(find.byIcon(Icons.palette_outlined));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Night Mode'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Night Mode'));
    await tester.pump();
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    expect(find.byType(SettingsScreen), findsOneWidget);
    final prefs = await SharedPreferences.getInstance();
    expect(prefs.getString(AppTheme.preferenceKey), 'Night Mode');
    expect(
        AppTheme.selected(AppState.selectedTheme).brightness, Brightness.dark);
  });

  test('old or unverified market rows cannot claim live prices', () {
    final row = <String, dynamic>{
      'crop': 'Banana',
      'variety': ' Nendran ',
      'grade': 'A',
      'modal_price': 30,
      'unit': 'kg',
      'is_live': true,
      'data_quality': 'LIVE',
      'validation_status': 'VALID',
      'source': 'Fixture',
      'observation_date': '2020-01-01'
    };
    expect(MarketPrice.fromJson(row).isLive, isFalse);
    expect(MarketPrice.fromJson(row).description(ml: false),
        'Banana · Nendran · Grade A');
    expect(MarketPrice.fromJson(row).description(ml: true),
        'Banana · Nendran · ഗ്രേഡ് A');
    row['observation_date'] = DateTime.now()
        .toUtc()
        .add(const Duration(hours: 5, minutes: 30))
        .toIso8601String()
        .split('T')
        .first;
    expect(MarketPrice.fromJson(row).isLive, isTrue);
    for (final invalid in [
      {'validation_status': 'REJECTED'},
      {'observation_date': '2999-01-01'},
      {'observation_date': '2026-02-31'},
      {'observation_date': null},
    ]) {
      expect(() => MarketPrice.fromJson({...row, ...invalid}),
          throwsFormatException);
    }
    row['is_fresh'] = false;
    expect(MarketPrice.fromJson(row).isLive, isFalse);
    row.remove('is_fresh');
    row['data_quality'] = 'STALE';
    expect(MarketPrice.fromJson(row).isLive, isFalse);
  });

  test('a loaded quote expires at midnight in India', () {
    const quote = MarketPrice(
        crop: 'Banana',
        price: 30,
        unit: 'kg',
        observationDate: '2026-12-31',
        isLive: true);
    expect(quote.isLiveAt(DateTime.utc(2026, 12, 31, 18, 29, 59)), isTrue);
    expect(quote.isLiveAt(DateTime.utc(2026, 12, 31, 18, 30)), isFalse);
  });

  testWidgets('language choice does not require location or voice',
      (tester) async {
    await show(tester, const LanguageSelectionScreen(), scale: 1);
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(find.text('മലയാളം'), findsOneWidget);
    final confirm = find.byKey(const Key('confirm-language'));
    expect(confirm.hitTestable(), findsOneWidget);
    final before = tester.getCenter(confirm);
    await tester.drag(
        find.byType(SingleChildScrollView).first, const Offset(0, -850));
    await tester.pumpAndSettle();
    expect(tester.getCenter(confirm), before);
    expect(confirm.hitTestable(), findsOneWidget);
  });

  testWidgets('large text keeps both roles and Continue reachable',
      (tester) async {
    await show(tester, const RoleSelectionScreen());
    expect(tester.takeException(), isNull);
    await tester.ensureVisible(find.text('Farmer / Producer'));
    await tester.tap(find.text('Farmer / Producer'));
    await tester.pump();
    await tester.ensureVisible(find.text('Continue'));
    expect(tester.widget<ElevatedButton>(find.byType(ElevatedButton)).onPressed,
        isNotNull);
  });
  for (final screen in [
    const OtpScreen(),
    const SettingsScreen(),
    const ThemeSelectionScreen()
  ]) {
    testWidgets('${screen.runtimeType} fits large text', (tester) async {
      await show(tester, screen);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }
  testWidgets('login fits a small phone at double text size', (tester) async {
    await show(tester, const LoginScreen());
    expect(tester.takeException(), isNull);
  });
  testWidgets('prices and income actions need no account or phone input',
      (tester) async {
    await show(tester, const LoginScreen(), scale: 1);
    await tester.pumpAndSettle();
    expect(find.byType(TextField), findsNothing);
    expect(find.byKey(const ValueKey('guest-prices')), findsOneWidget);
    final grow = find.byKey(const ValueKey('guest-grow'));
    await tester.ensureVisible(grow);
    await tester.tap(grow);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('plant-banana')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('try-leaves')), findsOneWidget);
    expect(await TokenService.getAccessToken(), isNull);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'guest plan uses chosen district and water without saving a fake account',
      (tester) async {
    await show(
        tester,
        QuickPlot(
            fetchWeather: ({lat, lng}) async => WeatherData(
                district: 'Palakkad',
                state: 'Kerala',
                temperature: 29,
                condition: 'Clear',
                humidity: 60,
                windSpeedKmH: 5,
                updatedAt: DateTime.now())),
        scale: 1);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('district-Palakkad')));
    await tester.pumpAndSettle();
    final water = find.byKey(const ValueKey('water-true'));
    await tester.ensureVisible(water);
    await tester.tap(water);
    await tester.pumpAndSettle();
    final options = tester.widget<CropOptions>(find.byType(CropOptions));
    expect(options.status['plot_district'], 'Palakkad');
    expect(options.status['irrigation'], isTrue);
    expect(options.status['telemetry']['area_acres'], 1);
    expect(options.status['calendar_only'], isTrue);
    final state = tester.state<CropOptionsState>(find.byType(CropOptions));
    expect(state.summaryForHome, isNotEmpty);
    expect(state.suggestedCrop, isNotNull);
    expect(await TokenService.getAccessToken(), isNull);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'missing weather gives historical comparison without an invented crop forecast',
      (tester) async {
    await show(tester, QuickPlot(fetchWeather: ({lat, lng}) async => null),
        scale: 1);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('district-Palakkad')));
    await tester.pumpAndSettle();
    final water = find.byKey(const ValueKey('water-true'));
    await tester.ensureVisible(water);
    await tester.tap(water);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('guest-history')), findsOneWidget);
    expect(find.byType(CropOptions), findsNothing);
    expect(find.textContaining('2023–24 district'), findsOneWidget);
  });

  test(
      'changing Google account clears unscoped saved farm and logout disables automatic return',
      () async {
    SharedPreferences.setMockInitialValues({
      'farm_payload': '{"id":42}',
      TokenService.googleUserKey: 1,
      'district': 'Palakkad',
      'user_preferred_locale': 'ml'
    });
    await TokenService.prepareGoogleSession(2, '', '', 'second-account');
    final prefs = await SharedPreferences.getInstance();
    expect(prefs.getString('farm_payload'), isNull);
    expect(prefs.getString('district'), isNull);
    expect(prefs.getString('user_preferred_locale'), 'ml');
    expect(prefs.getInt(TokenService.googleUserKey), 2);
    expect(prefs.getString(TokenService.googleAccountKey), 'second-account');
    await TokenService.logout();
    expect(prefs.getString(TokenService.googleAccountKey), isNull);
    expect(prefs.getInt(TokenService.googleUserKey), isNull);
  });

  testWidgets('district audio preview and exact area support Malayalam digits',
      (tester) async {
    await show(tester, QuickPlot(fetchWeather: ({lat, lng}) async => null),
        scale: 1);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('next-district')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('use-district')));
    await tester.pumpAndSettle();
    expect(find.text('Thrissur'), findsOneWidget);
    final other = find.byKey(const Key('custom-area'));
    await tester.ensureVisible(other);
    await tester.tap(other);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '0');
    await tester.tap(find.byKey(const Key('apply-area')));
    await tester.pumpAndSettle();
    expect(find.text('Check the area'), findsOneWidget);
    await tester.enterText(find.byType(TextField), '൨.൧൩');
    await tester.tap(find.byKey(const Key('apply-area')));
    await tester.pumpAndSettle();
    expect(find.text('2.13 acres'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'signed-in comparison keeps the plot area and has no sign-in prompts',
      (tester) async {
    await show(tester,
        const EasyFarm.fromPlot(plotDistrict: 'Palakkad', plotAcres: 2.134),
        scale: 1);
    await tester.pumpAndSettle();
    expect(find.text('Open my saved farm by phone'), findsNothing);
    await tester.tap(find.byKey(const Key('guest-plan')));
    await tester.pumpAndSettle();
    expect(find.text('Palakkad'), findsOneWidget);
    expect(find.text('2.13 acres'), findsOneWidget);
    expect(
        (await SharedPreferences.getInstance())
            .getString('guest_kerala_district'),
        isNull);
    expect(tester.takeException(), isNull);
  });

  Future<void> markPlot(DateTime stamp) =>
      FarmMapDraftService.saveDraft(FarmBoundaryDraft(
          draftKey: GuestPlot.key,
          plotName: 'Guest',
          measurementMethod: 'MANUAL_MAP',
          vertices: const [
            LatLng(10.78, 76.65),
            LatLng(10.78, 76.651),
            LatLng(10.781, 76.651),
            LatLng(10.781, 76.65)
          ],
          isPolygonClosed: true,
          pendingSync: false,
          updatedAt: stamp));

  testWidgets(
      'returning to a measured plot skips mapping and applies its water answer',
      (tester) async {
    await show(tester, const SizedBox.shrink(), scale: 1);
    final stamp = DateTime.utc(2026, 8, 21);
    await markPlot(stamp);
    final plot = (await GuestPlot.load())!;
    await plot.remember('Palakkad', water: false);
    final saved = (await GuestPlot.load())!;
    await tester.pumpWidget(ProviderScope(
        child: MaterialApp(
            home: QuickPlot(
                savedPlot: saved, fetchWeather: ({lat, lng}) async => null))));
    await tester.pumpAndSettle();
    expect(find.text('Palakkad'), findsOneWidget);
    expect(find.byKey(const Key('mapped-area')), findsOneWidget);
    expect(find.textContaining(saved.acres.toStringAsFixed(2)), findsOneWidget);
    expect(find.byKey(const Key('guest-history')), findsOneWidget);
    expect(find.byKey(const Key('custom-area')), findsNothing);
    await tester.tap(find.byKey(const Key('water-true')));
    await tester.pumpAndSettle();
    expect((await GuestPlot.load())!.irrigation, isTrue);
    await markPlot(stamp.add(const Duration(seconds: 1)));
    final edited = (await GuestPlot.load())!;
    expect(edited.irrigation, isNull);
    expect(edited.district, isNull);
  });

  test('market voice keeps unknown queries intact', () {
    expect(marketCropQuery('വാഴ'), 'Banana');
    expect(marketCropQuery('നിലക്കടല'), 'Groundnut');
    expect(marketCropQuery('ഇന്ന് നെല്ലിന്റെ വില എത്ര?'), 'Paddy');
    expect(marketCropQuery('തക്കാളിക്ക് ഇന്ന് എന്ത് വില'), 'Tomato');
    expect(marketCropQuery('Ginger'), 'Ginger');
    expect(marketCropQuery('തേങ്ങ അല്ല'), 'തേങ്ങ അല്ല');
  });
  testWidgets('guest can preview, reverse and confirm districts by icon',
      (tester) async {
    final saved = AppState.activeFarm;
    addTearDown(() => AppState.activeFarm = saved);
    AppState.activeFarm = const LocationState();
    await show(tester, const MarketScreen(), scale: 1);
    await tester.tap(find.byIcon(Icons.arrow_back_ios_new));
    await tester.pump();
    expect(find.text('Thiruvananthapuram'), findsOneWidget);
    await tester.tap(find.byIcon(Icons.arrow_forward_ios));
    await tester.pump();
    expect(find.text('Palakkad'), findsOneWidget);
    expect(find.byType(TextField), findsNothing);
    await tester.tap(find.byIcon(Icons.check));
    // The search field is available while prices are still loading.
    await tester.pump();
    expect(find.byType(TextField), findsOneWidget);
    expect(AppState.activeFarm.district, isEmpty);
  });

  testWidgets('guest can choose a district without changing the farm',
      (tester) async {
    final saved = AppState.activeFarm;
    addTearDown(() => AppState.activeFarm = saved);
    AppState.activeFarm = const LocationState();
    await show(tester, const MarketScreen(), scale: 1);
    expect(find.textContaining('Choose a district'), findsOneWidget);
    await tester.tap(find.byType(DropdownButtonFormField<String>));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Palakkad').last);
    await tester.tap(find.text('Palakkad').last);
    // The search field is available while prices are still loading.
    await tester.pump();
    expect(find.byType(TextField), findsOneWidget);
    expect(AppState.activeFarm.district, isEmpty);
  });
}
