import 'dart:async';

import 'package:agrikey/widgets/decision_evidence.dart';
import 'package:agrikey/l10n/app_localizations.dart';
import 'package:agrikey/main.dart';
import 'package:agrikey/models/decision_plan.dart';
import 'package:agrikey/models/farm.dart';
import 'package:agrikey/screens/crop_advisory_screen.dart';
import 'package:agrikey/screens/farmer_onboarding_screen.dart';
import 'package:agrikey/screens/login_screen.dart';
import 'package:agrikey/services/api_service.dart';
import 'package:agrikey/services/decision_service.dart';
import 'package:agrikey/services/token_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeDecisionService extends DecisionService {
  final Future<SavedFarmProfile> Function() onGetFarm;
  final Future<FarmOnboardingResult> Function(FarmOnboardingRequestDto)?
      onSaveFarm;
  final Future<DecisionPlanResponse> Function(DecisionPlanRequest)?
      onCreatePlan;
  final Future<Map<String, dynamic>> Function(String? geoType)? onAutoRecommend;

  const _FakeDecisionService({
    required this.onGetFarm,
    this.onSaveFarm,
    this.onCreatePlan,
    this.onAutoRecommend,
  });

  @override
  Future<SavedFarmProfile> getSavedFarmProfile() => onGetFarm();

  @override
  Future<FarmOnboardingResult> saveFarmProfile(
      FarmOnboardingRequestDto request) {
    if (onSaveFarm != null) return onSaveFarm!(request);
    return Future.value(
      const FarmOnboardingResult(
        status: 'success',
        farmerProfileId: 12,
        summaryMessage: 'Saved',
      ),
    );
  }

  @override
  Future<DecisionPlanResponse> createDecisionPlan(DecisionPlanRequest request) {
    if (onCreatePlan != null) return onCreatePlan!(request);
    return Future.value(_samplePlan('OPTIMAL'));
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
  }) {
    if (onAutoRecommend != null) return onAutoRecommend!(geoType);
    return Future.value({});
  }
}

SavedFarmProfile _sampleFarm({bool areaComplete = true}) {
  return SavedFarmProfile(
    farmerProfileId: 12,
    state: 'Kerala',
    district: 'Palakkad',
    subDistrict: 'Alathur',
    plots: [
      Plot(
        id: 1,
        plotName: 'North Field',
        acreage: areaComplete ? 2.5 : null,
        areaHa: areaComplete ? 1.0117 : null,
        soilType: 'ALLUVIAL',
        waterSource: 'Canal',
      ),
    ],
    totalAcreage: areaComplete ? 2.5 : null,
    totalAreaHa: areaComplete ? 1.0117 : null,
    farmAreaComplete: areaComplete,
    warnings: areaComplete ? const [] : const ['Plot area missing.'],
    defaultSoilType: 'ALLUVIAL',
    defaultWaterSource: 'Canal',
    latestSoilHealthCard: SavedSoilHealthCard(
      id: 3,
      phLevel: 6.1,
      organicCarbonPercent: 1.1,
      testingLabName: 'Palakkad Lab',
      issueDate: DateTime.utc(2026, 4, 15, 14, 30),
    ),
  );
}

DecisionPlanResponse _samplePlan(String status) {
  return DecisionPlanResponse.fromJson({
    'api_schema_version': 'decision-api-v1.0',
    'ranking_engine_version': 'mcda-ranking-v1.0',
    'allocation_engine_version': 'allocation-v1.0',
    'plan_status': status,
    'farm_context': {
      'authorized_farmer_profile_id': 12,
      'state': 'Kerala',
      'district': 'Palakkad',
      'farm_area_ha': 1.0117,
      'original_farm_area': 2.5,
      'original_area_unit': 'acres',
    },
    'ranking': {
      'ranking_engine_version': 'mcda-ranking-v1.0',
      'primary_ranked_crops': status == 'OPTIMAL'
          ? [
              {
                'crop_id': 'paddy',
                'crop_name': 'Paddy',
                'canonical_market_name': 'Paddy(Dhan)(Common)',
                'feasibility_status': 'FEASIBLE',
                'recommendation_tier': 'PRIMARY_RANKED',
                'priority_rank': 1,
                'total_score': 84.0,
                'observed_weighted_sum': 78.0,
                'evidence_coverage_pct': 92.0,
                'meets_evidence_threshold': true,
                'is_provisional': true,
                'evidence_quality': 'HIGH',
                'criterion_scores': [],
                'financial_summary': {
                  'financial_status': 'complete',
                  'expected_net_return_per_ha_inr': 42000.0,
                },
                'risk_assessment': {},
                'feasibility': {
                  'crop_id': 'paddy',
                  'crop_name': 'Paddy',
                  'status': 'FEASIBLE'
                },
              }
            ]
          : [],
      'conditional_ranked_crops': [],
      'excluded_crops': [],
      'recommendation_summary': 'Summary for $status',
    },
    'allocation': {
      'allocation_engine_version': 'allocation-v1.0',
      'solver_method': 'scipy.optimize.linprog(highs)',
      'solver_status': status,
      'solver_message': status == 'SOLVER_ERROR' ? 'HiGHS numerical error' : '',
      'objective_value_inr': status == 'OPTIMAL' ? 42491.0 : null,
      'farm_area_ha': 1.0117,
      'allocated_area_ha': status == 'OPTIMAL' ? 1.0117 : 0.0,
      'unused_area_ha': status == 'OPTIMAL' ? 0.0 : 1.0117,
      'total_cultivation_cost_inr': status == 'OPTIMAL' ? 45000.0 : 0.0,
      'crop_allocations': status == 'OPTIMAL'
          ? [
              {
                'crop_id': 'paddy',
                'crop_name': 'Paddy',
                'canonical_market_name': 'Paddy(Dhan)(Common)',
                'feasibility_status': 'FEASIBLE',
                'mcda_rank': 1,
                'mcda_score': 84.0,
                'allocated_area_ha': 1.0117,
                'allocated_pct_of_farm': 100.0,
                'expected_net_return_per_ha_inr': 42000.0,
                'expected_total_net_return_inr': 42491.0,
                'cultivation_cost_per_ha_inr': 45000.0,
                'total_cultivation_cost_inr': 45526.0,
              }
            ]
          : [],
      'enforced_constraints': [],
      'omitted_constraints': [],
    },
    'missing_inputs':
        status == 'INSUFFICIENT_DATA' ? ['seasonal_climate_normal'] : [],
    'warnings': ['Test warning notice'],
    'disclaimers': ['Model optimum only.'],
  });
}

Widget _wrapScreen(Widget child, DecisionService fakeService) {
  return ProviderScope(
    overrides: [
      decisionServiceProvider.overrideWithValue(fakeService),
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
      home: child,
    ),
  );
}

void main() {
  testWidgets('observed prices and soil estimates do not imply a price forecast', (tester) async {
    final fin = FinancialSummarySnapshot.fromJson({
      'price_source_type': 'OBSERVED_WITH_HISTORY',
      'price_source': 'AGMARKNET',
      'expected_price_inr_per_tonne': 25000,
      'price_lower_inr_per_tonne': 20000,
      'price_upper_inr_per_tonne': 30000,
      'price_is_stale': true,
    });
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: DecisionEvidence(
      price: fin.priceEvidence,
      status: const {
        'soil': {'provenance': 'SOILGRIDS_SPATIAL_ESTIMATE', 'source': 'ISRIC'},
        'missing_evidence': ['cost_coverage'],
      },
    ))));
    for (final value in ['Observed price', 'AGMARKNET', 'Estimated soil', 'ISRIC', 'stale', 'Check all growing costs']) {
      expect(find.textContaining(value, findRichText: true), findsOneWidget);
    }
    expect(find.textContaining('Prediction interval', findRichText: true), findsNothing);
  });
  testWidgets('shared field gaps appear once and explain the next step', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: DecisionEvidence(
      status: {
        'agronomic_missing_evidence': ['soil_ph', 'et0'],
        'crop_financial_gate_results': [
          {'crop_name': 'Paddy', 'status': 'NOT_EVALUATED', 'blocking_evidence': ['soil_ph', 'et0']},
          {'crop_name': 'Banana', 'status': 'NOT_EVALUATED', 'blocking_evidence': ['soil_ph', 'et0']},
        ],
        'telemetry': {'open_meteo': {'is_climatology_fallback': true}},
      },
    ))));
    for (final phrase in ['Check soil pH', 'Estimated water loss', 'check my soil', 'long-term averages']) {
      expect(find.textContaining(phrase, findRichText: true), findsOneWidget);
    }
  });

  testWidgets('per-crop financial gates explain withheld profit scenarios', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: DecisionEvidence(
      status: {
        'crop_financial_gate_results': [
          {
            'crop_id': 'paddy',
            'crop_name': 'Paddy',
            'status': 'BLOCKED',
            'blocking_evidence': ['price_forecast', 'cost_coverage'],
            'explanation': ['The available price model is not promoted.'],
          },
          {
            'crop_id': 'banana',
            'crop_name': 'Banana',
            'status': 'NOT_EVALUATED',
            'blocking_evidence': ['soil_ph'],
          },
        ],
      },
    ))));

    expect(find.textContaining('Paddy', findRichText: true), findsOneWidget);
    expect(find.textContaining('No verified price forecast ready to use', findRichText: true), findsOneWidget);
    expect(find.textContaining('Check all growing costs', findRichText: true), findsOneWidget);
    expect(find.textContaining('not promoted', findRichText: true), findsOneWidget);
    expect(find.textContaining('Banana', findRichText: true), findsOneWidget);
    expect(find.textContaining('Check soil pH', findRichText: true), findsOneWidget);
  });

  testWidgets('Malayalam explains missing price and harvest information', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: DecisionEvidence(
      malayalam: true,
      status: {
        'financial_missing_evidence': ['price_forecast', 'yield_forecast'],
      },
    ))));
    expect(find.textContaining('വില പ്രവചനം ലഭ്യമല്ല', findRichText: true), findsOneWidget);
    expect(find.textContaining('വിളവിന്റെ കണക്ക് ലഭ്യമല്ല', findRichText: true), findsOneWidget);
  });

  testWidgets('verified interval, dates and coverage are kept with the forecast', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: DecisionEvidence(
      price: {
        'forecast_verified': true,
        'price_source_type': 'VALIDATED_FORECAST',
        'price_source': 'Test model',
        'price_target_date': '2027-01-31',
        'price_lower_inr_per_tonne': 20000,
        'price_upper_inr_per_tonne': 30000,
        'evidence_coverage_pct': 84.5,
      },
      status: {'market': {'last_updated_at': '2026-12-01'}},
    ))));
    for (final value in ['Forecast price', '20000–₹30000', '2027-01-31', '84.5%', '2026-12-01']) {
      expect(find.textContaining(value, findRichText: true), findsOneWidget);
    }
  });
  setUp(() {
    SharedPreferences.setMockInitialValues({});
  });

  testWidgets('CropAdvisoryScreen shows onboarding prompt on 404 saved profile',
      (tester) async {
    final service = _FakeDecisionService(
      onGetFarm: () async =>
          throw const ApiException(statusCode: 404, message: 'Not found'),
    );
    await tester.pumpWidget(_wrapScreen(const CropAdvisoryScreen(), service));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('Complete Your Farm Profile'), findsOneWidget);
    expect(find.text('Complete Farm Onboarding'), findsOneWidget);
  });

  testWidgets(
      'CropAdvisoryScreen prompts explicit farm area when farmAreaComplete is false',
      (tester) async {
    final service = _FakeDecisionService(
      onGetFarm: () async => _sampleFarm(areaComplete: false),
    );
    await tester.pumpWidget(_wrapScreen(const CropAdvisoryScreen(), service));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.textContaining('Farm area missing'), findsOneWidget);
    expect(find.text('Farm Area *'), findsOneWidget);
  });

  testWidgets(
      'CropAdvisoryScreen renders loading state and OPTIMAL/INFEASIBLE/INSUFFICIENT_DATA/SOLVER_ERROR',
      (tester) async {
    for (final status in [
      'OPTIMAL',
      'INFEASIBLE',
      'INSUFFICIENT_DATA',
      'SOLVER_ERROR'
    ]) {
      final completer = Completer<DecisionPlanResponse>();
      final service = _FakeDecisionService(
        onGetFarm: () async => _sampleFarm(areaComplete: true),
        onCreatePlan: (_) => completer.future,
      );
      await tester.pumpWidget(_wrapScreen(const CropAdvisoryScreen(), service));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      await tester.ensureVisible(find.text('Generate Farm Decision Plan'));
      await tester.tap(find.text('Generate Farm Decision Plan'));
      await tester.pump();
      expect(find.byType(CircularProgressIndicator), findsOneWidget);

      completer.complete(_samplePlan(status));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
      expect(find.text('Plan Status: $status'), findsOneWidget);
      expect(find.textContaining('Test warning notice'), findsOneWidget);
    }
  });

  testWidgets(
      'FarmerOnboardingScreen supports multiple plots, validation failure, and 409 conflict',
      (tester) async {
    final service = _FakeDecisionService(
      onGetFarm: () async => _sampleFarm(areaComplete: true),
      onSaveFarm: (_) async => throw const ApiException(
          statusCode: 409, message: 'CropRecord FK exists'),
    );
    await tester
        .pumpWidget(_wrapScreen(const FarmerOnboardingScreen(), service));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('Plot #1'), findsOneWidget);
    await tester.tap(find.text('Add Plot'));
    await tester.pump();
    expect(find.text('Plot #2'), findsOneWidget);

    // Validation failure on empty acreage for Plot #2
    await tester.ensureVisible(find.text('Save & Continue'));
    await tester.tap(find.text('Save & Continue'));
    await tester.pump();
    expect(find.textContaining('valid positive number'), findsOneWidget);

    // Remove Plot #2 and submit -> triggers 409 conflict display
    final removeBtn = find.byIcon(Icons.delete_outline).last;
    await tester.ensureVisible(removeBtn);
    await tester.tap(removeBtn);
    await tester.pump();

    await tester.ensureVisible(find.text('Save & Continue'));
    await tester.tap(find.text('Save & Continue'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.textContaining('historical harvest or activity records'),
        findsOneWidget);
  });

  testWidgets(
      'FarmerOnboardingScreen prefills livestock/poultry/aquaculture and preserves them on plot-only edit',
      (tester) async {
    FarmOnboardingRequestDto? capturedReq;
    final farmWithUnits = SavedFarmProfile(
      farmerProfileId: 12,
      state: 'Kerala',
      district: 'Palakkad',
      plots: [
        Plot(
            id: 1,
            plotName: 'North Field',
            acreage: 2.5,
            areaHa: 1.0117,
            soilType: 'ALLUVIAL',
            waterSource: 'Canal'),
      ],
      livestock: [
        Livestock(id: 10, animalType: 'Cow', breed: 'Vechur', headCount: 3)
      ],
      poultry: [Poultry(id: 20, birdType: 'Hen', birdCount: 15)],
      aquaculture: [
        Aquaculture(
            id: 30,
            pondName: 'Pond 1',
            pondSizeAcres: 0.5,
            fishSpecies: 'Karimeen')
      ],
      totalAcreage: 2.5,
      totalAreaHa: 1.0117,
      farmAreaComplete: true,
    );

    final service = _FakeDecisionService(
      onGetFarm: () async => farmWithUnits,
      onSaveFarm: (req) async {
        capturedReq = req;
        return const FarmOnboardingResult(
            status: 'success', farmerProfileId: 12, summaryMessage: 'Updated');
      },
    );

    await tester
        .pumpWidget(_wrapScreen(const FarmerOnboardingScreen(), service));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('Livestock #1'), findsOneWidget);
    expect(find.text('Poultry #1'), findsOneWidget);
    expect(find.text('Pond #1'), findsOneWidget);

    await tester.ensureVisible(find.text('Save & Continue'));
    await tester.tap(find.text('Save & Continue'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(capturedReq, isNotNull);
    expect(capturedReq!.livestock?.length, 1);
    expect(capturedReq!.livestock?.first.animalType, 'Cow');
    expect(capturedReq!.poultry?.length, 1);
    expect(capturedReq!.aquaculture?.length, 1);
  });

  testWidgets(
      'CropAdvisoryScreen renders M4 excluded/conditional crops and M3 weights/sensitivity',
      (tester) async {
    final fullPlan = DecisionPlanResponse.fromJson({
      'api_schema_version': 'decision-api-v1.0',
      'ranking_engine_version': 'mcda-ranking-v1.0',
      'allocation_engine_version': 'allocation-v1.0',
      'plan_status': 'OPTIMAL',
      'farm_context': {
        'authorized_farmer_profile_id': 12,
        'state': 'Kerala',
        'district': 'Palakkad',
        'farm_area_ha': 1.0117,
        'original_farm_area': 2.5,
        'original_area_unit': 'acres',
      },
      'ranking': {
        'ranking_engine_version': 'mcda-ranking-v1.0',
        'weight_configuration': {
          'weights_version': 'mcda-weights-v1.0-provisional',
          'is_provisional': true,
          'provisional_notice': 'Provisional v1.0 MCDA weights.',
        },
        'primary_ranked_crops': [],
        'conditional_ranked_crops': [],
        'excluded_crops': [],
        'recommendation_summary': 'Summary',
        'sensitivity_analysis': {
          'baseline_top_crop_id': 'paddy',
          'scenario_count': 1,
          'rank_stability_label': 'HIGH',
          'methodology_note': 'Rank stability is not statistical confidence.',
          'scenarios': [
            {
              'scenario_name': 'Profit Focus',
              'top_crop_id': 'paddy',
              'rank_changes_from_baseline': {'paddy': 0},
            }
          ],
        },
      },
      'allocation': {
        'allocation_engine_version': 'allocation-v1.0',
        'solver_method': 'scipy.optimize.linprog(highs)',
        'solver_status': 'OPTIMAL',
        'objective_value_inr': 40000.0,
        'farm_area_ha': 1.0117,
        'allocated_area_ha': 1.0117,
        'unused_area_ha': 0.0,
        'total_cultivation_cost_inr': 45000.0,
        'crop_allocations': [],
        'excluded_crops': [
          {
            'crop_id': 'ginger',
            'crop_name': 'Ginger',
            'feasibility_status': 'FEASIBLE',
            'exclusion_category': 'MISSING_FINANCIAL_RETURN',
            'reasons': ['No verified price'],
            'missing_inputs': ['mandi_price'],
          }
        ],
        'conditional_crops_separated': [
          {
            'crop_id': 'banana',
            'crop_name': 'Banana',
            'feasibility_status': 'CONDITIONALLY_FEASIBLE',
            'exclusion_category': 'CONDITIONAL_SEPARATED',
            'reasons': ['Requires conditional crop toggle'],
          }
        ],
      },
    });

    final service = _FakeDecisionService(
      onGetFarm: () async => _sampleFarm(areaComplete: true),
      onCreatePlan: (_) async => fullPlan,
    );
    await tester.pumpWidget(_wrapScreen(const CropAdvisoryScreen(), service));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    await tester.ensureVisible(find.text('Generate Farm Decision Plan'));
    await tester.tap(find.text('Generate Farm Decision Plan'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('Excluded from M4 Optimization'), findsOneWidget);
    expect(find.textContaining('Ginger [MISSING_FINANCIAL_RETURN]'),
        findsOneWidget);
    expect(find.text('Conditional Crops Separated from Primary Allocation'),
        findsOneWidget);
    expect(find.textContaining('MCDA Criterion Weights'), findsOneWidget);
    expect(find.textContaining('MCDA Weight Sensitivity (HIGH stability)'),
        findsOneWidget);
  });

  testWidgets(
      'AgriKeyApp global onSessionExpired clears farm state and navigates to /login',
      (tester) async {
    SharedPreferences.setMockInitialValues(
        {'access_token': 'old-tok', 'refresh_token': 'old-ref'});
    await tester.pumpWidget(const ProviderScope(child: AgriKeyApp()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(ApiService.onSessionExpired, isNotNull);
    await TokenService.logout();
    ApiService.onSessionExpired!.call();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(find.byType(LoginScreen), findsOneWidget);
  });

  testWidgets(
      'CropAdvisoryScreen shows ambiguity prompt and hides no-alternatives message when AMBIGUOUS',
      (tester) async {
    SharedPreferences.setMockInitialValues({});
    final service = _FakeDecisionService(
      onGetFarm: () async => _sampleFarm(areaComplete: true),
      onAutoRecommend: (geoType) async => {
        'geo_resolution_status': 'AMBIGUOUS',
        'geo_candidates': [
          {
            'geo_id': 'IN-KL-PKD-BLK-6049',
            'official_name': 'Chittur Block Panchayat',
            'geo_type': 'BLOCK'
          },
          {
            'geo_id': 'IN-KL-PKD-MUN-252178',
            'official_name': 'Chittur-Thathamangalam Municipality',
            'geo_type': 'MUNICIPALITY'
          },
        ],
        'recommended_alternatives': [],
        'stale_warnings': ['Multiple entities match Chittur.'],
        'data_collection_status': {
          'weather': {'data_quality': 'DEFERRED'},
          'soil': {'provenance': 'DEFERRED'},
          'market': {'data_quality': 'DEFERRED'}
        },
      },
    );

    await tester.pumpWidget(_wrapScreen(const CropAdvisoryScreen(), service));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    await tester
        .ensureVisible(find.text('Compare crops for this land'));
    await tester.tap(find.text('Compare crops for this land'));
    await tester.runAsync(() async {
      await Future.delayed(const Duration(milliseconds: 50));
    });
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(
        find.textContaining(
            'Multiple administrative localities match this name'),
        findsOneWidget);
    expect(find.text('Chittur Block Panchayat (BLOCK)'), findsOneWidget);
    expect(find.text('Chittur-Thathamangalam Municipality (MUNICIPALITY)'),
        findsOneWidget);
    expect(
      find.textContaining('No crop currently clears the evidence bar'),
      findsNothing,
    );
  });

  testWidgets(
      'CropAdvisoryScreen shows no-alternatives message on non-ambiguous empty result',
      (tester) async {
    SharedPreferences.setMockInitialValues({});
    final service = _FakeDecisionService(
      onGetFarm: () async => _sampleFarm(areaComplete: true),
      onAutoRecommend: (geoType) async => {
        'geo_resolution_status': 'RESOLVED',
        'geo_candidates': [],
        'recommended_alternatives': [],
        'stale_warnings': [],
        'data_collection_status': {
          'weather': {'data_quality': 'UNAVAILABLE'},
          'soil': {'provenance': 'UNAVAILABLE'},
          'market': {'data_quality': 'UNAVAILABLE'}
        },
      },
    );

    await tester.pumpWidget(_wrapScreen(const CropAdvisoryScreen(), service));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    await tester
        .ensureVisible(find.text('Compare crops for this land'));
    await tester.tap(find.text('Compare crops for this land'));
    await tester.runAsync(() async {
      await Future.delayed(const Duration(milliseconds: 50));
    });
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(
      find.textContaining('No crop currently clears the evidence bar'),
      findsOneWidget,
    );
  });

  testWidgets(
      'CropAdvisoryScreen empty recommendation surfaces the missing evidence',
      (tester) async {
    SharedPreferences.setMockInitialValues({});
    final service = _FakeDecisionService(
      onGetFarm: () async => _sampleFarm(areaComplete: true),
      onAutoRecommend: (geoType) async => {
        'geo_resolution_status': 'RESOLVED',
        'geo_candidates': [],
        'recommended_alternatives': [],
        'crop_financial_gate_results': [
          {
            'crop_id': 'paddy',
            'crop_name': 'Paddy',
            'status': 'BLOCKED',
            'blocking_evidence': ['price_forecast'],
          },
        ],
        'stale_warnings': [],
        'data_collection_status': {
          'weather': {'data_quality': 'UNAVAILABLE'},
          'soil': {'provenance': 'UNAVAILABLE'},
          'market': {'data_quality': 'UNAVAILABLE'},
          'missing_evidence': ['price_forecast', 'yield_forecast', 'cost_coverage'],
          'recommendation_status': 'EVIDENCE_INSUFFICIENT',
        },
      },
    );

    await tester.pumpWidget(_wrapScreen(const CropAdvisoryScreen(), service));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    await tester.ensureVisible(find.text('Compare crops for this land'));
    await tester.tap(find.text('Compare crops for this land'));
    await tester.runAsync(() async {
      await Future.delayed(const Duration(milliseconds: 50));
    });
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(
      find.textContaining('Missing: a validated price forecast'),
      findsOneWidget,
    );
    expect(
      find.textContaining('No verified price forecast ready to use', findRichText: true),
      findsNWidgets(2), // Paddy and the plot-wide list of missing information.
    );
  });
}
