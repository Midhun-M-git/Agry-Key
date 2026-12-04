import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:agrikey/core/app_state.dart';
import 'package:agrikey/l10n/app_localizations.dart';
import 'package:agrikey/screens/dashboard_screen.dart';
import 'package:agrikey/screens/farmer_onboarding_screen.dart';
import 'package:agrikey/screens/location_setup_screen.dart';
import 'package:agrikey/services/api_service.dart';
import 'package:agrikey/services/token_service.dart';

Widget _buildTestApp({required Widget home}) {
  return ProviderScope(
    child: MaterialApp(
      locale: const Locale('en'),
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      home: home,
    ),
  );
}

Future<void> _pumpAsClearedOnboardingRoot(WidgetTester tester) async {
  await tester.pumpWidget(
    _buildTestApp(
      home: Builder(
        builder: (context) => Scaffold(
          body: ElevatedButton(
            onPressed: () {
              Navigator.pushAndRemoveUntil(
                context,
                MaterialPageRoute(
                  builder: (_) => const FarmerOnboardingScreen(),
                ),
                (route) => false,
              );
            },
            child: const Text('Start Onboarding'),
          ),
        ),
      ),
    ),
  );
  await tester.tap(find.text('Start Onboarding'));
  await tester.pumpAndSettle();
}

Future<void> _fillRequiredFields(WidgetTester tester) async {
  await tester.enterText(
    find.widgetWithText(TextField, 'State'),
    'Kerala',
  );
  await tester.enterText(
    find.widgetWithText(TextField, 'District'),
    'Palakkad',
  );
  await tester.enterText(
    find.widgetWithText(TextField, 'Farm Name'),
    'Green Valley',
  );
}

Future<void> _tapSaveAndContinue(WidgetTester tester) async {
  final btn = find.widgetWithText(ElevatedButton, 'Save & Continue');
  await tester.drag(find.byType(SingleChildScrollView), const Offset(0, -1500));
  await tester.pumpAndSettle();
  await tester.ensureVisible(btn);
  await tester.pumpAndSettle();
  await tester.tap(btn);
}

Future<void> _pumpUntilSettledDashboard(WidgetTester tester) async {
  // DashboardScreen embeds VoiceCompanionBar with a continuous pulse AnimationController,
  // so pumpAndSettle never finishes; pump bounded frames instead.
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    ApiService.mockSaveFarmOnboarding = null;
    AppState.farmerProfileId = 1;
    AppState.state = '';
    AppState.district = '';
    AppState.userLocation = '';
    AppState.farmName = '';
    AppState.userCrop = '';
    AppState.farmPayload = {};
  });

  tearDown(() {
    ApiService.mockSaveFarmOnboarding = null;
  });

  testWidgets('1. Successful farm save navigates to DashboardScreen without black screen', (tester) async {
    Map<String, dynamic>? capturedPayload;
    ApiService.mockSaveFarmOnboarding = (payload) async {
      capturedPayload = payload;
      return {
        'success': true,
        'status': 'success',
        'farmer_profile_id': 42,
        'configured_units': ['Crop Plot: 1.0 acres (RED_LOAMY soil)'],
        'summary_message': 'Configured',
      };
    };

    await _pumpAsClearedOnboardingRoot(tester);
    expect(find.byType(FarmerOnboardingScreen), findsOneWidget);

    await _fillRequiredFields(tester);
    await _tapSaveAndContinue(tester);
    await _pumpUntilSettledDashboard(tester);

    expect(capturedPayload, isNotNull);
    expect(capturedPayload!['state'], 'Kerala');
    expect(capturedPayload!['district'], 'Palakkad');
    expect(AppState.farmerProfileId, 42);
    expect(AppState.district, 'Palakkad');
    expect(await TokenService.isLocationConfirmed(), isTrue);

    expect(find.byType(FarmerOnboardingScreen), findsNothing);
    expect(find.byType(LocationSetupScreen), findsNothing);
    expect(find.byType(DashboardScreen), findsOneWidget);
  });

  testWidgets('2. API failure shows error, preserves input, and allows retry', (tester) async {
    var failFirst = true;
    ApiService.mockSaveFarmOnboarding = (_) async {
      if (failFirst) {
        return {
          'success': false,
          'status_code': 500,
          'message': 'Database temporarily unavailable',
        };
      }
      return {
        'success': true,
        'farmer_profile_id': 77,
      };
    };

    await _pumpAsClearedOnboardingRoot(tester);
    await _fillRequiredFields(tester);
    await _tapSaveAndContinue(tester);
    await _pumpUntilSettledDashboard(tester);

    expect(find.byType(FarmerOnboardingScreen), findsOneWidget);
    expect(find.text('Database temporarily unavailable'), findsOneWidget);
    expect(find.widgetWithText(ElevatedButton, 'Save & Continue'), findsOneWidget);
    expect(find.text('Palakkad'), findsOneWidget);

    // Retry succeeds cleanly
    failFirst = false;
    await _tapSaveAndContinue(tester);
    await _pumpUntilSettledDashboard(tester);

    expect(find.byType(DashboardScreen), findsOneWidget);
    expect(AppState.farmerProfileId, 77);
  });

  testWidgets('3. Unavailable internet throws safely and keeps user on screen for retry', (tester) async {
    ApiService.mockSaveFarmOnboarding = (_) async {
      throw Exception('SocketException: Network is unreachable');
    };

    await _pumpAsClearedOnboardingRoot(tester);
    await _fillRequiredFields(tester);
    await _tapSaveAndContinue(tester);
    await _pumpUntilSettledDashboard(tester);

    expect(tester.takeException(), isNull);
    expect(find.byType(FarmerOnboardingScreen), findsOneWidget);
    expect(find.textContaining('Unable to save farm profile'), findsOneWidget);
    expect(find.widgetWithText(ElevatedButton, 'Save & Continue'), findsOneWidget);
  });

  testWidgets('4. Missing or null fields in API response do not crash navigation', (tester) async {
    ApiService.mockSaveFarmOnboarding = (_) async {
      return {
        'success': true,
        'farmer_profile_id': null,
        'configured_units': null,
        'summary_message': null,
      };
    };

    await _pumpAsClearedOnboardingRoot(tester);
    await _fillRequiredFields(tester);
    await _tapSaveAndContinue(tester);
    await _pumpUntilSettledDashboard(tester);

    expect(tester.takeException(), isNull);
    expect(AppState.farmerProfileId, 1);
    expect(find.byType(DashboardScreen), findsOneWidget);
  });

  testWidgets('5. Repeated Save & Continue taps do not send duplicate requests', (tester) async {
    final completer = Completer<Map<String, dynamic>>();
    var calls = 0;
    ApiService.mockSaveFarmOnboarding = (_) {
      calls++;
      return completer.future;
    };

    await _pumpAsClearedOnboardingRoot(tester);
    await _fillRequiredFields(tester);

    final btnFinder = find.byType(ElevatedButton).last;
    await tester.drag(find.byType(SingleChildScrollView), const Offset(0, -1500));
    await tester.pumpAndSettle();
    await tester.ensureVisible(btnFinder);
    await tester.pumpAndSettle();
    await tester.tap(btnFinder);
    await tester.pump();
    await tester.tap(btnFinder);
    await tester.tap(btnFinder);
    await tester.pump();

    expect(calls, 1);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);

    completer.complete({'success': true, 'farmer_profile_id': 99});
    await _pumpUntilSettledDashboard(tester);

    expect(calls, 1);
    expect(find.byType(DashboardScreen), findsOneWidget);
  });

  testWidgets('6. Navigating away mid-request avoids setState-after-dispose errors', (tester) async {
    final completer = Completer<Map<String, dynamic>>();
    ApiService.mockSaveFarmOnboarding = (_) => completer.future;

    await _pumpAsClearedOnboardingRoot(tester);
    await _fillRequiredFields(tester);
    await _tapSaveAndContinue(tester);
    await tester.pump();

    final BuildContext navContext = tester.element(find.byType(FarmerOnboardingScreen));
    Navigator.pushReplacement(
      navContext,
      MaterialPageRoute(
        builder: (_) => const Scaffold(body: Text('Left Screen')),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Left Screen'), findsOneWidget);

    completer.complete({'success': true, 'farmer_profile_id': 55});
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text('Left Screen'), findsOneWidget);
  });

  testWidgets('7. DashboardScreen renders saved profile data without redirecting to LocationSetupScreen', (tester) async {
    SharedPreferences.setMockInitialValues({
      'location_confirmed_by_user': true,
      'state': 'Kerala',
      'district': 'Palakkad',
      'user_location': 'Palakkad, Kerala',
      'farm_name': 'Green Valley',
    });
    AppState.state = 'Kerala';
    AppState.district = 'Palakkad';
    AppState.userLocation = 'Palakkad, Kerala';
    AppState.farmName = 'Green Valley';
    AppState.farmerProfileId = 42;

    await tester.pumpWidget(_buildTestApp(home: const DashboardScreen()));
    await _pumpUntilSettledDashboard(tester);

    expect(tester.takeException(), isNull);
    expect(find.byType(DashboardScreen), findsOneWidget);
    expect(find.byType(LocationSetupScreen), findsNothing);
    expect(find.text('Palakkad, Kerala'), findsOneWidget);
  });
}
