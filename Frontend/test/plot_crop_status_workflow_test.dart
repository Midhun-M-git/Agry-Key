import 'package:flutter/services.dart';
import 'dart:async';
import 'dart:convert';
import 'package:agrikey/models/weather.dart';
import 'package:agrikey/services/market_service.dart';
import 'package:agrikey/screens/ai_assistant_screen.dart';
import 'package:agrikey/widgets/farm_voice.dart';
import 'package:agrikey/services/tts_service.dart';
import 'package:agrikey/widgets/crop_options.dart';
import 'package:flutter/foundation.dart' as foundation;
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:latlong2/latlong.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:visibility_detector/visibility_detector.dart';

import 'package:agrikey/core/app_state.dart';
import 'package:agrikey/l10n/app_localizations.dart';
import 'package:agrikey/models/decision_plan.dart';
import 'package:agrikey/models/farm.dart';
import 'package:agrikey/screens/dashboard_screen.dart';
import 'package:agrikey/screens/plot_auto_analysis_screen.dart';
import 'package:agrikey/services/api_service.dart';
import 'package:agrikey/services/decision_service.dart';
import 'package:agrikey/widgets/front_page_income_card.dart';
import 'package:agrikey/screens/soil_health_screen.dart';

class _FakeWorkflowDecisionService extends DecisionService {
  Completer<void>? pausedAdvice;
  bool? storedCropSowed;
  String? storedCurrentCrop;
  int cropStatusUpdateCalls = 0;
  bool missingClay = false;
  bool twoPlots = false;
  int? requestedPlot;
  double? requestedLatitude;
  int adviceCalls = 0;

  _FakeWorkflowDecisionService({
    this.storedCropSowed,
  });

  @override
  Future<SavedFarmProfile> getSavedFarmProfile() async {
    return SavedFarmProfile(
      farmerProfileId: 77,
      state: 'Kerala',
      district: 'Thrissur',
      latitude: 10.5276,
      longitude: 76.2144,
      livestock: [if (twoPlots) Livestock(animalType: 'Cow', headCount: 2)],
      poultry: [if (twoPlots) Poultry(birdType: 'Hen', birdCount: 15)],
      plots: [
        if(twoPlots) Plot(id:9,plotName:'South plot',acreage:1,latitude:10.55,longitude:76.25,farmerConfirmed:true,cropSowed:true,currentCrop:'Banana'),
        Plot(
          id: 11,
          plotName: 'Home Plot',
          acreage: 0.34,
          areaHa: 0.1376,
          soilType: 'LATERITE',
          waterSource: 'Open Well',
          latitude: 10.5276,
          longitude: 76.2144,
          farmerConfirmed: true,
          cropSowed: storedCropSowed,
          currentCrop: storedCurrentCrop,
          cropsCurrentlyGrown:
              storedCropSowed == true && storedCurrentCrop != null
                  ? [storedCurrentCrop!]
                  : const [],
        ),
      ],
      totalAcreage: 0.34,
      totalAreaHa: 0.1376,
      farmAreaComplete: true,
    );
  }

  @override
  Future<Plot> updatePlotCropStatus(
    int plotId, {
    required bool cropSowed,
    String? currentCrop,
  }) async {
    cropStatusUpdateCalls++;
    storedCropSowed = cropSowed;
    storedCurrentCrop = cropSowed ? currentCrop : null;
    return Plot(
      id: plotId,
      plotName: 'Home Plot',
      acreage: 0.34,
      areaHa: 0.1376,
      soilType: 'LATERITE',
      waterSource: 'Open Well',
      latitude: 10.5276,
      longitude: 76.2144,
      farmerConfirmed: true,
      cropSowed: storedCropSowed,
      currentCrop: storedCurrentCrop,
      cropsCurrentlyGrown: storedCropSowed == true && storedCurrentCrop != null
          ? [storedCurrentCrop!]
          : const [],
    );
  }

  @override
  Future<Map<String, dynamic>> autoRecommendCrops({
    bool backgroundRefresh = false,
    bool remoteSoil = false,
    int? plotId,
    double? latitude,
    double? longitude,
    String? village,
    String? subDistrict,
    String? district,
    String? state,
    String? geoType,
    String locationSource = 'GPS',
    String? originalCrop,
    String? season,
    double? farmArea,
    String areaUnit = 'acres',
    bool? irrigationAvailable,
    double? budgetInr,
    String riskPreference = 'BALANCED',
    Map<String, List<FarmerCostItemInput>>? farmerCostsByCrop,
  }) async {
    adviceCalls++;
    requestedPlot=plotId;
    requestedLatitude=latitude;
    if (pausedAdvice != null) {
      expect(backgroundRefresh, isTrue);
      await pausedAdvice!.future;
    }
    // Realistic non-ML cached mandi + cost response (forecast_verified=false)
    return {
      'location_context': {'state': 'Kerala', 'district': 'Thrissur'},
      'geo_resolution_status': 'RESOLVED',
      'data_collection_status': {
        if (missingClay) 'agronomic_missing_evidence': ['clay'],
        'weather': {'status': 'AVAILABLE', 'data_quality': 'HISTORICAL'},
        'soil': {'status': 'AVAILABLE', 'provenance': 'FARMER_LABORATORY'},
        'market': {'status': 'AVAILABLE', 'data_quality': 'HISTORICAL'},
        'fuel': {'status': 'UNAVAILABLE'},
        'telemetry': {
          'season': 'RABI',
          'seasonal_candidates': ['paddy', 'banana'],
          'seasonal_details': {
            'banana': {'crop_name': 'Banana', 'region': 'Kerala', 'window': 'ALL_SEASON'},
            'paddy': {'crop_name': 'Paddy', 'region': 'Kerala', 'window': 'PUNCHA'},
          },
        },
      },
      'recommended_alternatives': [
        {
          'crop_id': 'banana',
          'crop_name': 'Banana',
          'suitability_status': 'FEASIBLE',
          'recommendation_tier': 'EVIDENCE_BACKED_ESTIMATE',
          'forecast_verified': false,
          'price_source_type': 'CACHED_MANDI',
          'price_observation_date': '2026-12-11',
          'cost_coverage_status': 'COMPLETE_COSTS',
          'expected_yield_t_ha': 28.0,
          'expected_price_inr_per_tonne': 42000.0,
          'total_cultivation_cost_inr': 22000.0,
          'expected_net_profit_inr': 38000.0,
          'confidence_level': 'MEDIUM',
          'data_quality': 'HISTORICAL',
          'market_availability': '2 mandis',
          'main_risks': <String>[],
          'explanation': 'Strong return from Thrissur mandi cache.',
        },
        {
          'crop_id': 'paddy',
          'crop_name': 'Paddy',
          'suitability_status': 'FEASIBLE',
          'recommendation_tier': 'EVIDENCE_BACKED_ESTIMATE',
          'forecast_verified': false,
          'price_source_type': 'CACHED_MANDI',
          'price_observation_date': '2026-12-11',
          'cost_coverage_status': 'COMPLETE_COSTS',
          'expected_yield_t_ha': 4.2,
          'expected_price_inr_per_tonne': 28500.0,
          'total_cultivation_cost_inr': 9500.0,
          'expected_net_profit_inr': 14200.0,
          'confidence_level': 'MEDIUM',
          'data_quality': 'HISTORICAL',
          'market_availability': '2 mandis',
          'main_risks': <String>[],
          'explanation': 'Reliable season match.',
        },
      ],
      'stale_warnings': <String>[],
    };
  }

  @override
  Future<DecisionPlanResponse> createDecisionPlan(DecisionPlanRequest request) {
    throw UnimplementedError();
  }
}

class _OfflineProfileService extends _FakeWorkflowDecisionService {
  @override
  Future<SavedFarmProfile> getSavedFarmProfile() async {
    throw const ApiException(message: 'Offline', isNetworkError: true);
  }
}

Widget _wrapApp(Widget home, DecisionService service) {
  return ProviderScope(
    overrides: [decisionServiceProvider.overrideWithValue(service)],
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

Future<void> _withExpectedMockFallbackLogsSuppressed(
  Future<void> Function() body,
) async {
  final originalDebugPrint = foundation.debugPrint;
  foundation.debugPrint = (String? message, {int? wrapWidth}) {
    // These are expected fallback messages from mocked, offline dashboard tests.
    const benignMockPrefixes = [
      'Farm weather unavailable:',
      '[Dashboard] Farm estimate load failed:',
    ];
    if (message != null &&
        benignMockPrefixes.any((prefix) => message.startsWith(prefix))) {
      return;
    }
    originalDebugPrint(message, wrapWidth: wrapWidth);
  };
  try {
    await body();
  } finally {
    foundation.debugPrint = originalDebugPrint;
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    VisibilityDetectorController.instance.updateInterval = Duration.zero;
    ApiService.clientOverride =
        MockClient((_) async => http.Response('{}', 200));
    SharedPreferences.setMockInitialValues({
      'location_confirmed_by_user': true,
      'state': 'Kerala',
      'district': 'Thrissur',
      'user_location': 'Thrissur, Kerala',
    });
    AppState.farmerProfileId = 77;
    AppState.state = 'Kerala';
    AppState.district = 'Thrissur';
    AppState.userLocation = 'Thrissur, Kerala';
    AppState.farmPayload = {'farmer_profile_id': 77};
  });

  tearDown(() {
    ApiService.clientOverride = null;
    VisibilityDetectorController.instance.updateInterval =
        const Duration(milliseconds: 500);
  });

  testWidgets('offline Main Plot restores water and weather without a saved decision', (tester) async {
    final now = DateTime.now().toUtc();
    final token = base64Url.encode(utf8.encode(jsonEncode({'sub': 'test'})));
    final plot = Plot(id: 11, plotName: 'Main Plot', acreage: 2.13,
        latitude: 10.77, longitude: 76.65, farmerConfirmed: true, cropSowed: false);
    final place = {'latitude': plot.latitude, 'longitude': plot.longitude,
      'district': 'Palakkad', 'state': 'Kerala'};
    SharedPreferences.setMockInitialValues({
      'access_token': 'test.$token.test',
      'farm_payload': jsonEncode({...place, 'farmer_profile_id': 77, 'plots': [plot.toJson()]}),
      'plot_address_v1_77': jsonEncode(place),
      'farm_v2_test_water_11': jsonEncode({'at': now.toIso8601String(), 'water': true}),
      'farm_v2_test_weather_11': jsonEncode({
        'farmLat': plot.latitude, 'farmLng': plot.longitude,
        ...WeatherData(district: 'Palakkad', state: 'Kerala', temperature: 34,
            humidity: 38, condition: 'Cloudy', windSpeedKmH: 3, updatedAt: now).toJson()
      }),
    });
    await tester.pumpWidget(_wrapApp(const DashboardScreen(), _OfflineProfileService()));
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(find.textContaining('Seasonal option'), findsOneWidget);
    expect(find.textContaining('Check soil and water first'), findsNothing);
    // A district refresh finishes after the saved plot is already on screen.
    // The leading card, voice intro and counteroffer must agree.
    final day = MarketPrice.indiaTime(now).toIso8601String().split('T').first;
    await DistrictPriceCache.write('Kerala', 'Palakkad', [
      for (final row in [('A', 6400), ('B', 7600)])
        {'crop': 'Banana', 'mandi': row.$1, 'price': row.$2, 'unit': 'quintal',
         'state': 'Kerala', 'district': 'Palakkad', 'official_source': 'AGMARKNET',
         'observation_date': day, 'validation_status': 'VALID'},
    ]);
    await tester.pumpAndSettle();
    final card = tester.state<CropOptionsState>(find.byType(CropOptions));
    final summary = card.summaryForHome;
    expect(summary, contains('Banana'));
    expect(summary, contains('₹70.00/kg'));
    expect(summary, contains('₹51.55/kg'));
    expect(card.canCheckOffer, isTrue);
    expect(card.surveyFor('banana')!.scenario!.markets, 2);
    final change = find.byKey(const Key('edit-irrigation'));
    await tester.ensureVisible(change);
    await tester.pumpAndSettle();
    await tester.tap(change);
    await tester.pumpAndSettle();
    expect(find.text('Can you irrigate during dry spells?'), findsOneWidget);
    const channel = MethodChannel('flutter_tts');
    final spoken = <String>[];
    final messenger = tester.binding.defaultBinaryMessenger;
    final muted = TTSService.isMuted;
    TTSService.isMuted = false;
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == 'isLanguageAvailable') return true;
      if (call.method == 'speak') spoken.add(call.arguments.toString());
      return 1;
    });
    addTearDown(() {
      messenger.setMockMethodCallHandler(channel, null);
      TTSService.isMuted = muted;
    });
    final talk = find.text('Listen and talk').first;
    await tester.ensureVisible(talk);
    await tester.pumpAndSettle();
    await tester.tap(talk);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    final voice = tester.widget<FarmVoice>(find.byType(FarmVoice));
    expect(voice.caption, contains(summary));
    expect(spoken.any((line) => line.contains('70.00')), isTrue, reason: spoken.toString());
    final dialogue = tester.widget<AIAssistantScreen>(find.byType(AIAssistantScreen)).plotDialogue!;
    expect(dialogue.answer('എന്റെ ലാഭം എത്രയാണ്'), contains('₹70.00/kg'));
    expect(dialogue.answer('40'), contains('loss'));
    expect(dialogue.answer('ചെലവ് എത്ര'), contains('₹462453'));
    voice.close();
    await tester.pumpAndSettle();
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('soil help speaks once and rechecks without any typing', (tester) async {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    const channel = MethodChannel('flutter_tts');
    final spoken = <String>[];
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == 'isLanguageAvailable') return true;
      if (call.method == 'speak') spoken.add(call.arguments.toString());
      return 1;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    final service = _FakeWorkflowDecisionService()..missingClay = true;
    await tester.pumpWidget(_wrapApp(const DashboardScreen(), service));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(spoken.where((s) => s.contains('No typing needed')), hasLength(1), reason: spoken.toString());
    final retry = find.byKey(const Key('check-soil-again'));
    await tester.ensureVisible(retry);
    await tester.pumpAndSettle();
    final before = service.adviceCalls;
    await tester.tap(retry);
    await tester.pumpAndSettle();
    expect(service.adviceCalls, before + 1);
    expect(spoken.where((s) => s.contains('No typing needed')), hasLength(1), reason: spoken.toString());
    expect(spoken.last, contains('don’t need to type'));
    expect(find.byType(SoilHealthScreen), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('missing clay opens the right plot and returning checks advice again', (tester) async {
    await _withExpectedMockFallbackLogsSuppressed(() async {
      final service = _FakeWorkflowDecisionService()..missingClay = true;
      await tester.pumpWidget(_wrapApp(const DashboardScreen(), service));
      for (var i = 0; i < 8; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      expect(find.text('Add a soil test for this plot'), findsNothing);
      expect(find.byKey(const Key('hear-soil-help')), findsOneWidget);
      final action = find.byKey(const Key('soil-help-details'));
      await tester.ensureVisible(action);
      await tester.pumpAndSettle();
      await tester.tap(action);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      final screen = find.byType(SoilHealthScreen);
      expect(tester.widget<SoilHealthScreen>(screen).initialPlotId, 11);
      final calls = service.adviceCalls;
      service.missingClay = false;
      Navigator.of(tester.element(screen)).pop();
      await tester.pumpAndSettle();
      expect(service.adviceCalls, greaterThan(calls));
      expect(action, findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  });

  testWidgets('switching plots changes advice and coordinates without entering costs', (tester) async {
    await _withExpectedMockFallbackLogsSuppressed(() async {
      final service=_FakeWorkflowDecisionService(storedCropSowed:false)..twoPlots=true;
      await tester.pumpWidget(_wrapApp(const DashboardScreen(),service));
      await tester.pumpAndSettle();
      expect(service.requestedPlot,11);
      final home = find.byKey(const PageStorageKey('farm-home'));
      await tester.drag(home, const Offset(0, -170));
      await tester.pumpAndSettle();
      await tester.drag(home, const Offset(0, 300));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('compact-choice')),findsOneWidget);
      await tester.tap(find.byKey(const Key('home-plot-picker')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('South plot').last);
      await tester.pumpAndSettle();
      expect(service.requestedPlot,9);
      expect(tester.takeException(), isNull);
      expect(find.byKey(const PageStorageKey('household-9')), findsOneWidget);
      expect(find.textContaining('milk buyers'), findsOneWidget);
      expect(service.requestedLatitude,10.55);
      expect(find.text('Growing Banana'),findsOneWidget);
      expect(find.textContaining('Sort bunches'),findsOneWidget);
      expect(find.byType(ManualIncomePlan),findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  });
  testWidgets('Slow advice cannot block or undo a planting update', (tester) async {
    await _withExpectedMockFallbackLogsSuppressed(() async {
      final service = _FakeWorkflowDecisionService()..pausedAdvice = Completer<void>();
      await tester.pumpWidget(_wrapApp(const DashboardScreen(), service));
      for (var i = 0; i < 6; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      final button = find.byKey(const Key('plot_not_grown_btn'));
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pump(const Duration(milliseconds: 100));
      expect(service.cropStatusUpdateCalls, 1);
      service.pausedAdvice!.complete();
      await tester.pump(const Duration(milliseconds: 100));
      expect(button, findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  });

  testWidgets(
      'Dashboard withholds unverified returns and saves planning status',
      (tester) async {
    await _withExpectedMockFallbackLogsSuppressed(() async {
      final service = _FakeWorkflowDecisionService(storedCropSowed: null);

      await tester.pumpWidget(_wrapApp(const DashboardScreen(), service));
      for (var i = 0; i < 6; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }

      expect(find.byType(FrontPageIncomeCard), findsNothing);
      expect(
          find.byKey(const Key('plot_crop_status_prompt_card')), findsOneWidget);
      await tester.ensureVisible(find.byKey(const Key('plot_not_grown_btn')));
      await tester.tap(find.byKey(const Key('plot_not_grown_btn')));
      for (var i = 0; i < 6; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }

      expect(service.cropStatusUpdateCalls, 1);
      expect(service.storedCropSowed, isFalse);
      expect(find.byKey(const Key('plot_crop_status_prompt_card')), findsNothing);
      expect(find.byType(FrontPageIncomeCard), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  });

  testWidgets(
      'Recording Paddy keeps other seasonal options and explanations visible',
      (tester) async {
    await _withExpectedMockFallbackLogsSuppressed(() async {
      final service = _FakeWorkflowDecisionService(storedCropSowed: null);

      await tester.pumpWidget(_wrapApp(const DashboardScreen(), service));
      for (var i = 0; i < 6; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }

      final button = find.byKey(const Key('plot_already_grown_btn'));
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.text('What did you plant?'), findsOneWidget);
      await tester.enterText(find.byType(TextFormField).last, 'Paddy');
      await tester.pump();
      await tester.tap(find.textContaining('Record \u201cPaddy'));
      for (var i = 0; i < 6; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }

      expect(service.storedCropSowed, isTrue);
      expect(service.storedCurrentCrop, 'Paddy');
      expect(find.text('Growing Paddy'),findsOneWidget);
      expect(find.textContaining('grain moisture'), findsOneWidget);
      expect(find.byType(ManualIncomePlan),findsNothing);
      expect(find.text('Extra income • Paddy straw'), findsOneWidget);
      final plan = find.text('Plan the next crop');
      await tester.ensureVisible(plan);
      await tester.pumpAndSettle();
      await tester.tap(plan);
      await tester.pumpAndSettle();
      expect(find.text('Crops to consider this season'), findsNothing);
      final more = find.text('Why and other crops');
      await tester.ensureVisible(more);
      await tester.pumpAndSettle();
      await tester.tap(more);
      await tester.pumpAndSettle();
      expect(find.text('Crops to consider this season'), findsOneWidget);
      await tester.ensureVisible(find.text('Details'));
      await tester.tap(find.text('Details'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Kerala ALL SEASON'), findsOneWidget);
      expect(find.textContaining('Kerala PUNCHA'), findsNothing);
      expect(find.textContaining('We can’t confirm profit'), findsOneWidget);
      expect(find.byKey(const Key('plot_crop_status_prompt_card')), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  });

  testWidgets(
      'PlotAutoAnalysisScreen asks grown vs not grown and validates crop selection when sowed',
      (tester) async {
    final service = _FakeWorkflowDecisionService();

    await tester.pumpWidget(
      _wrapApp(
        const PlotAutoAnalysisScreen(
          plotId: 11,
          centroidLat: 10.5276,
          centroidLon: 76.2144,
          areaAcres: 0.34,
          areaCents: 34.0,
          areaHa: 0.1376,
          vertices: [
            LatLng(10.527, 76.214),
            LatLng(10.528, 76.214),
            LatLng(10.528, 76.215),
          ],
          measurementMethod: 'MANUAL_MAP',
          measurementSource: 'MAP_MARKED',
        ),
        service,
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('plot_analysis_crop_status_card')),
        findsOneWidget);

    // Selecting "Yes — Already grown" without picking a crop shows validation
    await tester.tap(find.byKey(const Key('analysis_already_grown_chip')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('confirm_save_plot_analysis')));
    await tester.pumpAndSettle();
    expect(
      find.text('Please choose which crop is currently grown on this plot.'),
      findsOneWidget,
    );
    expect(service.cropStatusUpdateCalls, 0);

    // Switching to "No — Suggest alternate crops" saves crop_sowed=false on confirm
    await tester.tap(find.byKey(const Key('analysis_not_grown_chip')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('confirm_save_plot_analysis')));
    await tester.pumpAndSettle();
    expect(service.cropStatusUpdateCalls, 1);
    expect(service.storedCropSowed, isFalse);
  });

  test('ApiService.requestJson preserves HTTP PATCH method and JSON body',
      () async {
    String? sentMethod;
    String? sentBody;
    ApiService.clientOverride = MockClient((request) async {
      sentMethod = request.method;
      sentBody = request.body;
      return http.Response('{"id": 2, "crop_sowed": true}', 200);
    });
    try {
      final res = await ApiService.requestJson(
        method: 'PATCH',
        endpoint: '/api/v1/onboarding/plots/2/crop-status',
        body: {'crop_sowed': true, 'current_crop': 'Paddy'},
      );
      expect(sentMethod, 'PATCH');
      expect(sentBody, contains('Paddy'));
      expect(res['crop_sowed'], isTrue);
    } finally {
      ApiService.clientOverride = null;
    }
  });
}
