import 'package:agrikey/core/app_state.dart';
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
