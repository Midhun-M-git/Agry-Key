import 'package:agrikey/models/decision_plan.dart';
import 'package:agrikey/models/farm.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('Farm DTOs', () {
    test('preserves nullable acreage, area_ha, incomplete farm area, warnings, and unit counts', () {
      final profile = SavedFarmProfile.fromJson({
        'farmer_profile_id': 42,
        'state': 'Kerala',
        'district': 'Palakkad',
        'sub_district': 'Alathur',
        'plots': [
          {
            'id': 10,
            'plot_name': 'North Plot',
            'acreage': 2.5,
            'area_ha': 1.011714,
            'soil_type': 'ALLUVIAL',
            'water_source': 'Canal',
          },
          {
            'id': 11,
            'plot_name': 'Legacy Incomplete Plot',
            'acreage': null,
            'area_ha': null,
            'soil_type': null,
            'water_source': null,
          },
        ],
        'total_acreage': null,
        'total_area_ha': null,
        'farm_area_complete': false,
        'warnings': ['Saved farm plot portfolio area is incomplete.'],
        'default_soil_type': 'ALLUVIAL',
        'default_water_source': 'Canal',
        'irrigation_available_inferred': null,
        'latest_soil_health_card': null,
        'unit_counts': {'plots': 2, 'livestock_units': 1},
      });

      expect(profile.farmerProfileId, 42);
      expect(profile.farmAreaComplete, isFalse);
      expect(profile.totalAcreage, isNull);
      expect(profile.totalAreaHa, isNull);
      expect(profile.plots.length, 2);
      expect(profile.plots[0].acreage, 2.5);
      expect(profile.plots[1].acreage, isNull);
      expect(profile.plots[1].areaHa, isNull);
      expect(profile.plots[1].soilType, isNull);
      expect(profile.plots[1].waterSource, isNull);
      expect(profile.warnings, ['Saved farm plot portfolio area is incomplete.']);
      expect(profile.unitCounts['plots'], 2);
      expect(profile.irrigationAvailableInferred, isNull);
    });

    test('parses SHC ISO datetime with timezone offset and preserves null pH and organic carbon', () {
      final shc = SavedSoilHealthCard.fromJson({
        'id': 7,
        'plot_id': 10,
        'shc_number': 'KL-PKD-007',
        'ph_level': null,
        'organic_carbon_percent': null,
        'nitrogen_status': 'MEDIUM',
        'phosphorus_status': 'HIGH',
        'potassium_status': 'LOW',
        'testing_lab_name': 'Palakkad Soil Lab',
        'issue_date': '2026-04-15T14:30:00+05:30',
      });

      expect(shc.id, 7);
      expect(shc.phLevel, isNull);
      expect(shc.organicCarbonPercent, isNull);
      expect(shc.issueDate, isNotNull);
      expect(shc.issueDate!.toUtc().year, 2026);
      expect(shc.issueDate!.toUtc().month, 4);
      expect(shc.issueDate!.toUtc().day, 15);
    });
  });

  group('DecisionPlanRequest serialization', () {
    test('uses snake_case, tri-state irrigation, omits absent budget, and excludes farmer_profile_id', () {
      final req = DecisionPlanRequest(
        state: 'Kerala',
        district: 'Palakkad',
        season: 'VIRIPPU',
        farmArea: 2.0,
        areaUnit: 'ha',
        water: const WaterPlanInput(
          irrigationAvailable: null,
          effectiveRainfallMm: 400.0,
        ),
        budget: null,
        observationDate: DateTime(2026, 5, 1, 16, 45),
      );

      final json = req.toJson();
      expect(json.containsKey('farmer_profile_id'), isFalse);
      expect(json['farm_area'], 2.0);
      expect(json['area_unit'], 'ha');
      expect(json['observation_date'], '2026-05-01');
      expect(json.containsKey('budget'), isFalse);
      expect(json['water']['irrigation_available'], isNull);
      expect(json['water']['effective_rainfall_mm'], 400.0);

      final reqNo = DecisionPlanRequest(
        state: 'Kerala',
        district: 'Palakkad',
        farmArea: 1.5,
        water: const WaterPlanInput(irrigationAvailable: false),
      );
      expect(reqNo.toJson()['water']['irrigation_available'], isFalse);
    });
  });

  test('serializes farmer costs and omits amount only for an explicit not-applicable item', () {
    final request = DecisionPlanRequest(
      state: 'Kerala',
      district: 'Palakkad',
      farmArea: 2.0,
      farmerCostsByCrop: {
        'paddy': const [
          FarmerCostItemInput(
            category: 'land_preparation',
            amount: 1250.0,
            unit: 'INR/acre',
          ),
          FarmerCostItemInput(
            category: 'packaging',
            notApplicable: true,
          ),
        ],
      },
    );

    final costs = (request.toJson()['farmer_costs_by_crop'] as Map<String, dynamic>)['paddy'] as List<dynamic>;
    expect(costs[0], {
      'category': 'land_preparation',
      'amount': 1250.0,
      'unit': 'INR/acre',
    });
    expect(costs[1], {
      'category': 'packaging',
      'unit': 'INR/acre',
      'not_applicable': true,
    });
    expect((costs[1] as Map<String, dynamic>).containsKey('amount'), isFalse);
  });

  group('DecisionPlanResponse parsing', () {
    test('preserves null financials and separates MCDA score from M4 objective_value_inr', () {
      final resp = DecisionPlanResponse.fromJson({
        'api_schema_version': 'decision-api-v1.0',
        'ranking_engine_version': 'mcda-ranking-v1.0',
        'allocation_engine_version': 'allocation-v1.0',
        'plan_status': 'OPTIMAL',
        'farm_context': {
          'authorized_farmer_profile_id': 42,
          'state': 'Kerala',
          'district': 'Palakkad',
          'farm_area_ha': 2.0,
          'original_farm_area': 2.0,
          'original_area_unit': 'ha',
          'risk_preference': 'BALANCED',
          'water_scope': 'unspecified',
          'budget_scope': 'unspecified',
        },
        'ranking': {
          'ranking_engine_version': 'mcda-ranking-v1.0',
          'primary_ranked_crops': [
            {
              'crop_id': 'paddy',
              'crop_name': 'Paddy',
              'canonical_market_name': 'Paddy(Dhan)(Common)',
              'feasibility_status': 'FEASIBLE',
              'recommendation_tier': 'PRIMARY_RANKED',
              'priority_rank': 1,
              'total_score': 82.4,
              'observed_weighted_sum': 74.1,
              'evidence_coverage_pct': 90.0,
              'meets_evidence_threshold': true,
              'is_provisional': true,
              'evidence_quality': 'HIGH',
              'criterion_scores': [],
              'financial_summary': {
                'financial_status': 'complete',
                'expected_net_return_per_ha_inr': 45000.0,
                'roi_percentage': null,
              },
              'risk_assessment': {},
              'feasibility': {
                'crop_id': 'paddy',
                'crop_name': 'Paddy',
                'status': 'FEASIBLE',
              },
            }
          ],
          'conditional_ranked_crops': [],
          'excluded_crops': [],
          'recommendation_summary': 'Paddy ranked #1.',
        },
        'allocation': {
          'allocation_engine_version': 'allocation-v1.0',
          'solver_method': 'scipy.optimize.linprog(highs)',
          'solver_status': 'OPTIMAL',
          'objective_value_inr': 90000.0,
          'farm_area_ha': 2.0,
          'allocated_area_ha': 2.0,
          'unused_area_ha': 0.0,
          'total_cultivation_cost_inr': 90000.0,
          'crop_allocations': [
            {
              'crop_id': 'paddy',
              'crop_name': 'Paddy',
              'canonical_market_name': 'Paddy(Dhan)(Common)',
              'feasibility_status': 'FEASIBLE',
              'mcda_rank': 1,
              'mcda_score': 82.4,
              'allocated_area_ha': 2.0,
              'allocated_pct_of_farm': 100.0,
              'expected_net_return_per_ha_inr': 45000.0,
              'expected_total_net_return_inr': 90000.0,
              'cultivation_cost_per_ha_inr': 45000.0,
              'total_cultivation_cost_inr': 90000.0,
            }
          ],
          'enforced_constraints': [],
          'omitted_constraints': [],
        },
        'input_provenance': {},
        'missing_inputs': ['available_budget'],
        'warnings': [],
        'disclaimers': ['Model optimum only.'],
      });

      expect(resp.planStatus, 'OPTIMAL');
      expect(resp.ranking.primaryRankedCrops.first.totalScore, 82.4);
      expect(resp.ranking.primaryRankedCrops.first.financialSummary.roiPercentage, isNull);
      expect(resp.allocation.objectiveValueInr, 90000.0);
      expect(resp.allocation.cropAllocations.first.allocatedAreaHa, 2.0);
      expect(resp.missingInputs.first.code, 'available_budget');
    });

    test('parses M4 excluded_crops, conditional_crops_separated, M3 weight_configuration, and ranking sensitivity_analysis', () {
      final resp = DecisionPlanResponse.fromJson({
        'api_schema_version': 'decision-api-v1.0',
        'ranking_engine_version': 'mcda-ranking-v1.0',
        'allocation_engine_version': 'allocation-v1.0',
        'plan_status': 'OPTIMAL',
        'farm_context': {
          'state': 'Kerala',
          'district': 'Palakkad',
          'farm_area_ha': 2.0,
          'original_farm_area': 2.0,
          'original_area_unit': 'ha',
        },
        'ranking': {
          'ranking_engine_version': 'mcda-ranking-v1.0',
          'weight_configuration': {
            'weights_version': 'mcda-weights-v1.0-provisional',
            'is_provisional': true,
            'provisional_notice': 'Provisional weights notice.',
            'agro_climatic_suitability': 0.25,
            'water_suitability': 0.15,
            'market_opportunity': 0.15,
            'expected_net_return': 0.20,
            'cultivation_cost_suitability': 0.10,
            'production_and_price_risk': 0.10,
            'market_accessibility': 0.05,
          },
          'primary_ranked_crops': [],
          'conditional_ranked_crops': [],
          'excluded_crops': [],
          'recommendation_summary': 'Ranked summary.',
          'sensitivity_analysis': {
            'baseline_top_crop_id': 'paddy',
            'scenario_count': 1,
            'rank_stability_label': 'HIGH',
            'methodology_note': 'Rank stability does NOT imply probability.',
            'scenarios': [
              {
                'scenario_name': 'Profit Focus',
                'top_crop_id': 'paddy',
                'rank_changes_from_baseline': {'paddy': 0, 'banana': 1},
              }
            ],
          },
        },
        'allocation': {
          'allocation_engine_version': 'allocation-v1.0',
          'solver_method': 'scipy.optimize.linprog(highs)',
          'solver_status': 'OPTIMAL',
          'farm_area_ha': 2.0,
          'allocated_area_ha': 2.0,
          'unused_area_ha': 0.0,
          'total_cultivation_cost_inr': 45000.0,
          'crop_allocations': [],
          'excluded_crops': [
            {
              'crop_id': 'ginger',
              'crop_name': 'Ginger',
              'feasibility_status': 'FEASIBLE',
              'exclusion_category': 'MISSING_FINANCIAL_RETURN',
              'reasons': ['Verified net return missing.'],
              'missing_inputs': ['mandi_price'],
            }
          ],
          'conditional_crops_separated': [
            {
              'crop_id': 'banana',
              'crop_name': 'Banana',
              'feasibility_status': 'CONDITIONALLY_FEASIBLE',
              'exclusion_category': 'CONDITIONAL_SEPARATED',
              'reasons': ['Conditional crops excluded unless enabled.'],
            }
          ],
        },
      });

      expect(resp.ranking.weightConfiguration?.isProvisional, isTrue);
      expect(resp.ranking.weightConfiguration?.agroClimaticSuitability, 0.25);
      expect(resp.ranking.sensitivityAnalysis?.rankStabilityLabel, 'HIGH');
      expect(resp.ranking.sensitivityAnalysis?.scenarios.first.rankChangesFromBaseline['banana'], 1);
      expect(resp.allocation.excludedCrops.single.exclusionCategory, 'MISSING_FINANCIAL_RETURN');
      expect(resp.allocation.conditionalCropsSeparated.single.cropName, 'Banana');
    });

    test('SavedFarmProfile parses livestock/poultry/aquaculture and FarmOnboardingRequestDto omits null unit categories', () {
      final profile = SavedFarmProfile.fromJson({
        'farmer_profile_id': 15,
        'state': 'Kerala',
        'district': 'Palakkad',
        'plots': [],
        'livestock': [
          {'id': 1, 'animal_type': 'Cow', 'breed': 'Vechur', 'head_count': 2, 'purpose': 'DAIRY'}
        ],
        'poultry': [
          {'id': 2, 'bird_type': 'Hen', 'bird_count': 12, 'purpose': 'EGGS'}
        ],
        'aquaculture': [
          {'id': 3, 'pond_name': 'Pond A', 'pond_size_acres': 0.5, 'fish_species': 'Tilapia'}
        ],
        'unit_counts': {'plots': 0, 'livestock_units': 1, 'poultry_units': 1, 'aquaculture_units': 1},
      });

      expect(profile.livestock.single.animalType, 'Cow');
      expect(profile.poultry.single.birdCount, 12);
      expect(profile.aquaculture.single.fishSpecies, 'Tilapia');

      final plotOnlyReq = FarmOnboardingRequestDto(
        state: 'Kerala',
        district: 'Palakkad',
        plots: [Plot(plotName: 'P1', acreage: 2.0, soilType: 'ALLUVIAL', waterSource: 'Canal')],
      );
      final json = plotOnlyReq.toJson();
      expect(json.containsKey('livestock'), isFalse);
      expect(json.containsKey('poultry'), isFalse);
      expect(json.containsKey('aquaculture'), isFalse);
    });
  });
}
