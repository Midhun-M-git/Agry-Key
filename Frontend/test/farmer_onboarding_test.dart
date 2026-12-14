import 'dart:convert';
import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';

import 'package:agrikey/core/app_state.dart';
import 'package:agrikey/l10n/app_localizations.dart';
import 'package:agrikey/models/decision_plan.dart';
import 'package:agrikey/models/farm.dart';
import 'package:agrikey/screens/dashboard_screen.dart';
import 'package:agrikey/screens/farmer_onboarding_screen.dart';
import 'package:agrikey/screens/location_setup_screen.dart';
import 'package:agrikey/services/api_service.dart';
import 'package:agrikey/services/decision_service.dart';

class _TestDecisionService extends DecisionService {
  final Future<SavedFarmProfile> Function() onGetFarm;
  final Future<FarmOnboardingResult> Function(FarmOnboardingRequestDto)?
      onSaveFarm;

  _TestDecisionService({required this.onGetFarm, this.onSaveFarm});

  @override
  Future<SavedFarmProfile> getSavedFarmProfile() => onGetFarm();

  @override
  Future<FarmOnboardingResult> saveFarmProfile(
      FarmOnboardingRequestDto request) {
    if (onSaveFarm != null) return onSaveFarm!(request);
    return Future.value(
      const FarmOnboardingResult(
        status: 'success',
        farmerProfileId: 42,
        configuredUnits: ['Plot 1: 1.0 acres'],
        summaryMessage: 'Configured',
      ),
    );
  }

  @override
  Future<DecisionPlanResponse> createDecisionPlan(DecisionPlanRequest request) {
    throw UnimplementedError();
  }
}

Widget _buildRouterApp({
  required DecisionService decisionService,
  String initialLocation = '/onboarding',
}) {
  final router = GoRouter(
    initialLocation: initialLocation,
    routes: [
      GoRoute(
        path: '/onboarding',
        builder: (_, __) => const FarmerOnboardingScreen(),
      ),
      GoRoute(
        path: '/dashboard',
        builder: (_, __) => const DashboardScreen(),
      ),
    ],
  );

  return ProviderScope(
    overrides: [decisionServiceProvider.overrideWithValue(decisionService)],
    child: MaterialApp.router(
      locale: const Locale('en'),
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      routerConfig: router,
    ),
  );
}

Widget _buildDirectApp(
    {required Widget home, DecisionService? decisionService}) {
  return ProviderScope(
    overrides: [
      if (decisionService != null)
        decisionServiceProvider.overrideWithValue(decisionService),
    ],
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

Future<void> _fillRequiredFields(WidgetTester tester) async {
  await tester.enterText(find.widgetWithText(TextField, 'State *'), 'Kerala');
  await tester.enterText(
      find.widgetWithText(TextField, 'District *'), 'Palakkad');
  await tester.enterText(
      find.widgetWithText(TextField, 'Plot Name *'), 'Green Valley');
  await tester.enterText(
      find.widgetWithText(TextField, 'Land Area (Acres) *'), '2.5');
  await tester.enterText(
    find.widgetWithText(TextField, 'Soil Type * (e.g. ALLUVIAL, LATERITE)'),
    'ALLUVIAL',
  );
  await tester.enterText(
    find.widgetWithText(
        TextField, 'Water Source * (e.g. Canal, Borewell, Rainfed)'),
    'Canal',
  );
}

Future<void> _tapSaveAndContinue(WidgetTester tester) async {
  final btn = find.widgetWithText(ElevatedButton, 'Save & Continue');
  await tester.ensureVisible(btn);
  await tester.pumpAndSettle();
  await tester.tap(btn);
}

Future<void> _pumpUntilSettledDashboard(WidgetTester tester) async {
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

SavedFarmProfile _emptyNotFoundOrSaved() {
  throw const ApiException(statusCode: 404, message: 'No farm profile');
}

SavedFarmProfile _savedProfileWithId(int id) {
  return SavedFarmProfile(
    farmerProfileId: id,
    state: 'Kerala',
    district: 'Palakkad',
    plots: [
      Plot(
        plotName: 'Green Valley',
        acreage: 2.5,
        soilType: 'ALLUVIAL',
        waterSource: 'Canal',
        cropsCurrentlyGrown: [],
      ),
    ],
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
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
    VisibilityDetectorController.instance.updateInterval =
        const Duration(milliseconds: 500);
  });

  tearDown(() {
    ApiService.mockSaveFarmOnboarding = null;
  });

  testWidgets(
      '1. Successful farm save navigates to DashboardScreen without black screen',
      (tester) async {
    FarmOnboardingRequestDto? capturedRequest;
    var saved = false;
    final svc = _TestDecisionService(
      onGetFarm: () async =>
          saved ? _savedProfileWithId(42) : _emptyNotFoundOrSaved(),
      onSaveFarm: (req) async {
        capturedRequest = req;
        saved = true;
        return const FarmOnboardingResult(
          status: 'success',
          farmerProfileId: 42,
          configuredUnits: ['Green Valley: 2.5 acres'],
          summaryMessage: 'Configured',
        );
      },
    );

    await tester.pumpWidget(_buildRouterApp(decisionService: svc));
    await tester.pumpAndSettle();
    expect(find.byType(FarmerOnboardingScreen), findsOneWidget);

    await _fillRequiredFields(tester);
    await _tapSaveAndContinue(tester);
    await _pumpUntilSettledDashboard(tester);

    expect(capturedRequest, isNotNull);
    expect(capturedRequest!.state, 'Kerala');
    expect(capturedRequest!.district, 'Palakkad');
    expect(AppState.farmerProfileId, 42);
    expect(find.byType(FarmerOnboardingScreen), findsNothing);
    expect(find.byType(LocationSetupScreen), findsNothing);
    expect(find.byType(DashboardScreen), findsOneWidget);
  });

  testWidgets('2. API failure shows error, preserves input, and allows retry',
      (tester) async {
    var failFirst = true;
    var saved = false;
    final svc = _TestDecisionService(
      onGetFarm: () async =>
          saved ? _savedProfileWithId(77) : _emptyNotFoundOrSaved(),
      onSaveFarm: (_) async {
        if (failFirst) {
          throw const ApiException(
            statusCode: 500,
            message: 'Database temporarily unavailable',
          );
        }
        saved = true;
        return const FarmOnboardingResult(
          status: 'success',
          farmerProfileId: 77,
          configuredUnits: ['Green Valley: 2.5 acres'],
          summaryMessage: 'Configured',
        );
      },
    );

    await tester.pumpWidget(_buildRouterApp(decisionService: svc));
    await tester.pumpAndSettle();

    await _fillRequiredFields(tester);
    await _tapSaveAndContinue(tester);
    await tester.pumpAndSettle();

    expect(find.byType(FarmerOnboardingScreen), findsOneWidget);
    expect(find.text('Database temporarily unavailable'), findsOneWidget);
    expect(
        find.widgetWithText(ElevatedButton, 'Save & Continue'), findsOneWidget);
    expect(find.text('Palakkad'), findsOneWidget);

    failFirst = false;
    await _tapSaveAndContinue(tester);
    await _pumpUntilSettledDashboard(tester);

    expect(find.byType(DashboardScreen), findsOneWidget);
    expect(AppState.farmerProfileId, 77);
  });

  testWidgets(
      '3. Unavailable internet throws safely and keeps user on screen for retry',
      (tester) async {
    final svc = _TestDecisionService(
      onGetFarm: () async => _emptyNotFoundOrSaved(),
      onSaveFarm: (_) async {
        throw const ApiException(
          isNetworkError: true,
          message: 'Network error. Please check your connection.',
        );
      },
    );

    await tester.pumpWidget(_buildRouterApp(decisionService: svc));
    await tester.pumpAndSettle();

    await _fillRequiredFields(tester);
    await _tapSaveAndContinue(tester);
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.byType(FarmerOnboardingScreen), findsOneWidget);
    expect(find.textContaining('Network error'), findsOneWidget);
    expect(
        find.widgetWithText(ElevatedButton, 'Save & Continue'), findsOneWidget);
  });

  testWidgets(
      '4. Missing or empty summaryMessage in API response does not crash navigation',
      (tester) async {
    var saved = false;
    final svc = _TestDecisionService(
      onGetFarm: () async =>
          saved ? _savedProfileWithId(1) : _emptyNotFoundOrSaved(),
      onSaveFarm: (_) async {
        saved = true;
        return const FarmOnboardingResult(
          status: 'success',
          farmerProfileId: 1,
          configuredUnits: [],
          summaryMessage: '',
        );
      },
    );

    await tester.pumpWidget(_buildRouterApp(decisionService: svc));
    await tester.pumpAndSettle();

    await _fillRequiredFields(tester);
    await _tapSaveAndContinue(tester);
    await _pumpUntilSettledDashboard(tester);

    expect(tester.takeException(), isNull);
    expect(AppState.farmerProfileId, 1);
    expect(find.byType(DashboardScreen), findsOneWidget);
  });

  testWidgets('5. Repeated Save & Continue taps do not send duplicate requests',
      (tester) async {
    final completer = Completer<FarmOnboardingResult>();
    var calls = 0;
    var saved = false;
    final svc = _TestDecisionService(
      onGetFarm: () async =>
          saved ? _savedProfileWithId(99) : _emptyNotFoundOrSaved(),
      onSaveFarm: (_) {
        calls++;
        return completer.future;
      },
    );

    await tester.pumpWidget(_buildRouterApp(decisionService: svc));
    await tester.pumpAndSettle();

    await _fillRequiredFields(tester);
    final btnFinder = find.byType(ElevatedButton).last;
    await tester.ensureVisible(btnFinder);
    await tester.pumpAndSettle();

    await tester.tap(btnFinder);
    await tester.pump();
    await tester.tap(btnFinder);
    await tester.tap(btnFinder);
    await tester.pump();

    expect(calls, 1);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);

    saved = true;
    completer.complete(
      const FarmOnboardingResult(
        status: 'success',
        farmerProfileId: 99,
        configuredUnits: [],
        summaryMessage: 'Saved',
      ),
    );
    await _pumpUntilSettledDashboard(tester);

    expect(calls, 1);
    expect(find.byType(DashboardScreen), findsOneWidget);
  });

  testWidgets(
      '6. Navigating away mid-request avoids setState-after-dispose errors',
      (tester) async {
    final completer = Completer<FarmOnboardingResult>();
    final svc = _TestDecisionService(
      onGetFarm: () async => _emptyNotFoundOrSaved(),
      onSaveFarm: (_) => completer.future,
    );

    await tester.pumpWidget(
      _buildDirectApp(
        decisionService: svc,
        home: const FarmerOnboardingScreen(),
      ),
    );
    await tester.pumpAndSettle();

    await _fillRequiredFields(tester);
    await _tapSaveAndContinue(tester);
    await tester.pump();

    final BuildContext navContext =
        tester.element(find.byType(FarmerOnboardingScreen));
    Navigator.pushReplacement(
      navContext,
      MaterialPageRoute(
        builder: (_) => const Scaffold(body: Text('Left Screen')),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Left Screen'), findsOneWidget);

    completer.complete(
      const FarmOnboardingResult(
        status: 'success',
        farmerProfileId: 55,
        configuredUnits: [],
        summaryMessage: 'Saved',
      ),
    );
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text('Left Screen'), findsOneWidget);
  });

  testWidgets(
      '7. DashboardScreen renders saved profile data without redirecting to LocationSetupScreen',
      (tester) async {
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

    await tester.pumpWidget(_buildDirectApp(home: const DashboardScreen()));
    await _pumpUntilSettledDashboard(tester);

    expect(tester.takeException(), isNull);
    expect(find.byType(DashboardScreen), findsOneWidget);
    expect(find.byType(LocationSetupScreen), findsNothing);
    expect(find.text('Palakkad, Kerala'), findsOneWidget);
  });
  testWidgets('Profile timeout preserves planting on the saved plot',
      (tester) async {
    SharedPreferences.setMockInitialValues({
      'access_token': 'test.${base64Url.encode(utf8.encode(jsonEncode({
            'sub': 'test'
          })))}.test',
      'farm_payload': jsonEncode({
        'farmer_profile_id': 42,
        'district': 'Thrissur',
        'state': 'Kerala',
        'plots': [
          {
            'id': 8,
            'farmer_confirmed': true,
            'latitude': 10.5,
            'longitude': 76.2,
            'acreage': 1
          }
        ]
      }),
      'plot_address_v1_42': jsonEncode({
        'district': 'Thrissur',
        'state': 'Kerala',
        'latitude': 10.5,
        'longitude': 76.2
      }),
    });
    await tester.pumpWidget(_buildRouterApp(
        initialLocation: '/dashboard',
        decisionService: _TestDecisionService(
            onGetFarm: () async => throw const ApiException(
                message: 'timeout', isNetworkError: true))));
    await _pumpUntilSettledDashboard(tester);
    expect(find.text('I already planted'), findsOneWidget);
    expect(find.textContaining('Using your saved plot'), findsOneWidget);
    expect(find.text('Weather: unknown'), findsNothing);
    final compare = find.text('Compare your own figures');
    await tester.ensureVisible(compare);
    await tester.tap(compare);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(tester.takeException(), isNull);
    expect(find.byType(ChoiceChip), findsWidgets);
    await tester.tap(compare);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.ensureVisible(find.text('I already planted'));
    await tester.tap(find.text('I already planted'));
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('What did you plant?'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
