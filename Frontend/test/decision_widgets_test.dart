import 'dart:async';
import 'package:agrikey/l10n/app_localizations.dart';
import 'package:agrikey/models/decision_plan.dart';
import 'package:agrikey/models/farm.dart';
import 'package:agrikey/screens/crop_advisory_screen.dart';
import 'package:agrikey/screens/farmer_onboarding_screen.dart';
import 'package:agrikey/services/api_service.dart';
import 'package:agrikey/services/decision_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FakeDecisionService extends DecisionService {
  final Future<SavedFarmProfile> Function() onGetFarm;
  final Future<FarmOnboardingResult> Function(FarmOnboardingRequestDto)? onSaveFarm;
  final Future<DecisionPlanResponse> Function(DecisionPlanRequest)? onCreatePlan;

  const _FakeDecisionService({
    required this.onGetFarm,
    this.onSaveFarm,
    this.onCreatePlan,
  });

  @override
  Future<SavedFarmProfile> getSavedFarmProfile() => onGetFarm();

  @override
  Future<FarmOnboardingResult> saveFarmProfile(FarmOnboardingRequestDto request) {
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
                'feasibility': {'crop_id': 'paddy', 'crop_name': 'Paddy', 'status': 'FEASIBLE'},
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
    'missing_inputs': status == 'INSUFFICIENT_DATA' ? ['seasonal_climate_normal'] : [],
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
  setUp(() {
    SharedPreferences.setMockInitialValues({});
  });

  testWidgets('CropAdvisoryScreen shows onboarding prompt on 404 saved profile', (tester) async {
    final service = _FakeDecisionService(
      onGetFarm: () async => throw const ApiException(statusCode: 404, message: 'Not found'),
    );
    await tester.pumpWidget(_wrapScreen(const CropAdvisoryScreen(), service));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('Complete Your Farm Profile'), findsOneWidget);
    expect(find.text('Complete Farm Onboarding'), findsOneWidget);
  });

  testWidgets('CropAdvisoryScreen prompts explicit farm area when farmAreaComplete is false', (tester) async {
    final service = _FakeDecisionService(
      onGetFarm: () async => _sampleFarm(areaComplete: false),
    );
    await tester.pumpWidget(_wrapScreen(const CropAdvisoryScreen(), service));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.textContaining('Farm Area Incomplete'), findsOneWidget);
    expect(find.text('Farm Area *'), findsOneWidget);
  });

  testWidgets('CropAdvisoryScreen renders loading state and OPTIMAL/INFEASIBLE/INSUFFICIENT_DATA/SOLVER_ERROR', (tester) async {
    for (final status in ['OPTIMAL', 'INFEASIBLE', 'INSUFFICIENT_DATA', 'SOLVER_ERROR']) {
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

  testWidgets('FarmerOnboardingScreen supports multiple plots, validation failure, and 409 conflict', (tester) async {
    final service = _FakeDecisionService(
      onGetFarm: () async => _sampleFarm(areaComplete: true),
      onSaveFarm: (_) async => throw const ApiException(statusCode: 409, message: 'CropRecord FK exists'),
    );
    await tester.pumpWidget(_wrapScreen(const FarmerOnboardingScreen(), service));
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
    expect(find.textContaining('historical harvest or activity records'), findsOneWidget);
  });
}
