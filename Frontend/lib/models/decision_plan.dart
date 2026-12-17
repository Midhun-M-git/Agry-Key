String? _formatDateOnly(DateTime? dt) {
  if (dt == null) return null;
  final y = dt.year.toString().padLeft(4, '0');
  final m = dt.month.toString().padLeft(2, '0');
  final d = dt.day.toString().padLeft(2, '0');
  return '$y-$m-$d';
}

double? _toDoubleOrNull(dynamic val) => (val is num && val.isFinite) ? val.toDouble() : null;
int? _toIntOrNull(dynamic val) => (val is num && val.isFinite) ? val.toInt() : null;
DateTime? _parseDateOrDateTime(dynamic val) {
  if (val == null) return null;
  final s = val.toString().trim();
  if (s.isEmpty) return null;
  return DateTime.tryParse(s);
}

List<String> _toStringList(dynamic val) {
  if (val is! List) return const [];
  return val.map((e) => e.toString()).toList();
}

Map<String, dynamic> _asMap(dynamic val) {
  if (val is Map<String, dynamic>) return val;
  if (val is Map) return Map<String, dynamic>.from(val);
  return const {};
}

Map<String, dynamic>? _asMapOrNull(dynamic val) {
  if (val == null) return null;
  if (val is Map<String, dynamic>) return val;
  if (val is Map) return Map<String, dynamic>.from(val);
  return null;
}

// ---------------------------------------------------------------------------
// Request DTOs (snake_case, strict backend schemas, no farmer_profile_id)
// ---------------------------------------------------------------------------

class SoilObservationInput {
  final String? soilType;
  final double? soilPh;
  final double? nitrogenKgHa;
  final double? phosphorusKgHa;
  final double? potassiumKgHa;
  final double? organicCarbonPct;
  final String? drainage;
  final bool useRegionalSoilEstimate;
  final String? source;
  final DateTime? observationDate;

  const SoilObservationInput({
    this.soilType,
    this.soilPh,
    this.nitrogenKgHa,
    this.phosphorusKgHa,
    this.potassiumKgHa,
    this.organicCarbonPct,
    this.drainage,
    this.useRegionalSoilEstimate = false,
    this.source,
    this.observationDate,
  });

  bool get hasAnyValue =>
      (soilType?.trim().isNotEmpty ?? false) ||
      soilPh != null ||
      nitrogenKgHa != null ||
      phosphorusKgHa != null ||
      potassiumKgHa != null ||
      organicCarbonPct != null ||
      (drainage?.trim().isNotEmpty ?? false) ||
      useRegionalSoilEstimate ||
      (source?.trim().isNotEmpty ?? false) ||
      observationDate != null;

  Map<String, dynamic> toJson() {
    return {
      if (soilType != null && soilType!.trim().isNotEmpty) 'soil_type': soilType!.trim(),
      if (soilPh != null) 'soil_ph': soilPh,
      if (nitrogenKgHa != null) 'nitrogen_kg_ha': nitrogenKgHa,
      if (phosphorusKgHa != null) 'phosphorus_kg_ha': phosphorusKgHa,
      if (potassiumKgHa != null) 'potassium_kg_ha': potassiumKgHa,
      if (organicCarbonPct != null) 'organic_carbon_pct': organicCarbonPct,
      if (drainage != null && drainage!.trim().isNotEmpty) 'drainage': drainage!.trim(),
      'use_regional_soil_estimate': useRegionalSoilEstimate,
      if (source != null && source!.trim().isNotEmpty) 'source': source!.trim(),
      if (observationDate != null) 'observation_date': _formatDateOnly(observationDate),
    };
  }
}

class ClimateObservationInput {
  final String? scope;
  final double? temperatureC;
  final double? rainfallMm;
  final double? humidityPct;
  final String? periodLabel;
  final String? source;
  final DateTime? observationDate;

  const ClimateObservationInput({
    this.scope,
    this.temperatureC,
    this.rainfallMm,
    this.humidityPct,
    this.periodLabel,
    this.source,
    this.observationDate,
  });

  bool get hasAnyValue =>
      temperatureC != null ||
      rainfallMm != null ||
      humidityPct != null ||
      (periodLabel?.trim().isNotEmpty ?? false) ||
      (source?.trim().isNotEmpty ?? false) ||
      observationDate != null;

  Map<String, dynamic> toJson() {
    return {
      if (scope != null && scope!.trim().isNotEmpty) 'scope': scope,
      if (temperatureC != null) 'temperature_c': temperatureC,
      if (rainfallMm != null) 'rainfall_mm': rainfallMm,
      if (humidityPct != null) 'humidity_pct': humidityPct,
      if (periodLabel != null && periodLabel!.trim().isNotEmpty) 'period_label': periodLabel!.trim(),
      if (source != null && source!.trim().isNotEmpty) 'source': source!.trim(),
      if (observationDate != null) 'observation_date': _formatDateOnly(observationDate),
    };
  }
}

class ClimatePlanInput {
  final ClimateObservationInput? currentWeather;
  final ClimateObservationInput? seasonalClimateNormal;
  final ClimateObservationInput? cropCycleForecast;

  const ClimatePlanInput({
    this.currentWeather,
    this.seasonalClimateNormal,
    this.cropCycleForecast,
  });

  bool get hasAnyWindow =>
      (currentWeather?.hasAnyValue ?? false) ||
      (seasonalClimateNormal?.hasAnyValue ?? false) ||
      (cropCycleForecast?.hasAnyValue ?? false);

  Map<String, dynamic> toJson() {
    return {
      if (currentWeather != null && currentWeather!.hasAnyValue)
        'current_weather': currentWeather!.toJson(),
      if (seasonalClimateNormal != null && seasonalClimateNormal!.hasAnyValue)
        'seasonal_climate_normal': seasonalClimateNormal!.toJson(),
      if (cropCycleForecast != null && cropCycleForecast!.hasAnyValue)
        'crop_cycle_forecast': cropCycleForecast!.toJson(),
    };
  }
}

class WaterPlanInput {
  /// Tri-state: null = Unknown/Not Provided, true = Yes, false = No.
  final bool? irrigationAvailable;
  final String? waterSource;
  final bool waterBudgetEnforced;
  final double? availableWater;
  final String? waterUnit;
  final String waterAreaScope;
  final double? effectiveRainfallMm;
  final double? soilMoistureContributionMm;
  final String? source;
  final DateTime? observationDate;

  const WaterPlanInput({
    this.irrigationAvailable,
    this.waterSource,
    this.waterBudgetEnforced = false,
    this.availableWater,
    this.waterUnit,
    this.waterAreaScope = 'unspecified',
    this.effectiveRainfallMm,
    this.soilMoistureContributionMm,
    this.source,
    this.observationDate,
  });

  Map<String, dynamic> toJson() {
    return {
      'irrigation_available': irrigationAvailable,
      if (waterSource != null && waterSource!.trim().isNotEmpty) 'water_source': waterSource!.trim(),
      'water_budget_enforced': waterBudgetEnforced,
      if (availableWater != null) 'available_water': availableWater,
      if (waterUnit != null && waterUnit!.trim().isNotEmpty) 'water_unit': waterUnit!.trim(),
      'water_area_scope': waterAreaScope,
      if (effectiveRainfallMm != null) 'effective_rainfall_mm': effectiveRainfallMm,
      if (soilMoistureContributionMm != null)
        'soil_moisture_contribution_mm': soilMoistureContributionMm,
      if (source != null && source!.trim().isNotEmpty) 'source': source!.trim(),
      if (observationDate != null) 'observation_date': _formatDateOnly(observationDate),
    };
  }
}

class BudgetPlanInput {
  final bool enforced;
  final double? availableBudget;
  final String budgetUnit;
  final String budgetAreaScope;
  final String? source;
  final DateTime? observationDate;

  const BudgetPlanInput({
    this.enforced = false,
    this.availableBudget,
    this.budgetUnit = 'INR',
    this.budgetAreaScope = 'unspecified',
    this.source,
    this.observationDate,
  });

  Map<String, dynamic> toJson() {
    return {
      'enforced': enforced,
      if (availableBudget != null) 'available_budget': availableBudget,
      'budget_unit': budgetUnit,
      'budget_area_scope': budgetAreaScope,
      if (source != null && source!.trim().isNotEmpty) 'source': source!.trim(),
      if (observationDate != null) 'observation_date': _formatDateOnly(observationDate),
    };
  }
}

class CropAreaBoundInput {
  final double? minArea;
  final double? maxArea;
  final String areaUnit;
  final bool mustPlant;
  final String? source;

  const CropAreaBoundInput({
    this.minArea,
    this.maxArea,
    this.areaUnit = 'ha',
    this.mustPlant = false,
    this.source,
  });

  Map<String, dynamic> toJson() {
    return {
      if (minArea != null) 'min_area': minArea,
      if (maxArea != null) 'max_area': maxArea,
      'area_unit': areaUnit,
      'must_plant': mustPlant,
      if (source != null && source!.trim().isNotEmpty) 'source': source!.trim(),
    };
  }
}

class FarmerCostItemInput {
  final String category;
  final double? amount;
  final String unit;
  final String? notes;
  final bool notApplicable;
  final bool? applicable;

  const FarmerCostItemInput({
    required this.category,
    this.amount,
    this.unit = 'INR/acre',
    this.notes,
    this.notApplicable = false,
    this.applicable,
  });

  Map<String, dynamic> toJson() {
    return {
      'category': category,
      if (amount != null) 'amount': amount,
      'unit': unit,
      if (notes != null && notes!.trim().isNotEmpty) 'notes': notes!.trim(),
      if (notApplicable) 'not_applicable': true,
      if (applicable != null) 'applicable': applicable,
    };
  }
}

class FarmerPriceOverrideInput {
  final double price;
  final String unit;

  const FarmerPriceOverrideInput({
    required this.price,
    this.unit = 'quintal',
  });

  Map<String, dynamic> toJson() => {'price': price, 'unit': unit};
}

class DecisionPreferences {
  final String riskPreference;
  final double? maxAcceptableLossPct;
  final bool allowScaleOfFinanceEstimates;
  final bool allowValidatedForecast;
  final bool includeConditionalCrops;
  final String? preferredMarket;
  final double? mandiDistanceKm;
  final double? marketableYieldPct;
  final double additionalSellingCostInr;
  final bool runSensitivity;
  final String? source;

  const DecisionPreferences({
    this.riskPreference = 'BALANCED',
    this.maxAcceptableLossPct,
    this.allowScaleOfFinanceEstimates = false,
    this.allowValidatedForecast = false,
    this.includeConditionalCrops = false,
    this.preferredMarket,
    this.mandiDistanceKm,
    this.marketableYieldPct,
    this.additionalSellingCostInr = 0.0,
    this.runSensitivity = true,
    this.source,
  });

  Map<String, dynamic> toJson() {
    return {
      'risk_preference': riskPreference,
      if (maxAcceptableLossPct != null) 'max_acceptable_loss_pct': maxAcceptableLossPct,
      'allow_scale_of_finance_estimates': allowScaleOfFinanceEstimates,
      'allow_validated_forecast': allowValidatedForecast,
      'include_conditional_crops': includeConditionalCrops,
      if (preferredMarket != null && preferredMarket!.trim().isNotEmpty)
        'preferred_market': preferredMarket!.trim(),
      if (mandiDistanceKm != null) 'mandi_distance_km': mandiDistanceKm,
      if (marketableYieldPct != null) 'marketable_yield_pct': marketableYieldPct,
      'additional_selling_cost_inr': additionalSellingCostInr,
      'run_sensitivity': runSensitivity,
      if (source != null && source!.trim().isNotEmpty) 'source': source!.trim(),
    };
  }
}

class DecisionPlanRequest {
  final String state;
  final String district;
  final String? taluk;
  final String? season;
  final int? plantingMonth;
  final int? maxDurationDays;
  final double farmArea;
  final String areaUnit;
  final double? irrigableArea;
  final String? irrigableAreaUnit;
  final double? farmerMinViableArea;
  final String? farmerMinViableAreaUnit;
  final List<String>? crops;
  final SoilObservationInput? soilInfo;
  final ClimatePlanInput? climate;
  final WaterPlanInput water;
  final BudgetPlanInput? budget;
  final Map<String, CropAreaBoundInput>? cropBounds;
  final Map<String, List<FarmerCostItemInput>>? farmerCostsByCrop;
  final Map<String, FarmerPriceOverrideInput>? farmerPricesByCrop;
  final DecisionPreferences preferences;
  final DateTime? observationDate;

  const DecisionPlanRequest({
    required this.state,
    required this.district,
    this.taluk,
    this.season,
    this.plantingMonth,
    this.maxDurationDays,
    required this.farmArea,
    this.areaUnit = 'ha',
    this.irrigableArea,
    this.irrigableAreaUnit,
    this.farmerMinViableArea,
    this.farmerMinViableAreaUnit,
    this.crops,
    this.soilInfo,
    this.climate,
    this.water = const WaterPlanInput(),
    this.budget,
    this.cropBounds,
    this.farmerCostsByCrop,
    this.farmerPricesByCrop,
    this.preferences = const DecisionPreferences(),
    this.observationDate,
  });

  /// Serializes strictly to backend `DecisionPlanRequest` (`extra="forbid"`, never emits `farmer_profile_id`).
  Map<String, dynamic> toJson() {
    return {
      'state': state,
      'district': district,
      if (taluk != null && taluk!.trim().isNotEmpty) 'taluk': taluk!.trim(),
      if (season != null && season!.trim().isNotEmpty) 'season': season!.trim(),
      if (plantingMonth != null) 'planting_month': plantingMonth,
      if (maxDurationDays != null) 'max_duration_days': maxDurationDays,
      'farm_area': farmArea,
      'area_unit': areaUnit,
      if (irrigableArea != null) 'irrigable_area': irrigableArea,
      if (irrigableAreaUnit != null) 'irrigable_area_unit': irrigableAreaUnit,
      if (farmerMinViableArea != null) 'farmer_min_viable_area': farmerMinViableArea,
      if (farmerMinViableAreaUnit != null) 'farmer_min_viable_area_unit': farmerMinViableAreaUnit,
      if (crops != null && crops!.isNotEmpty) 'crops': crops,
      if (soilInfo != null && soilInfo!.hasAnyValue) 'soil_info': soilInfo!.toJson(),
      if (climate != null && climate!.hasAnyWindow) 'climate': climate!.toJson(),
      'water': water.toJson(),
      if (budget != null) 'budget': budget!.toJson(),
      if (cropBounds != null && cropBounds!.isNotEmpty)
        'crop_bounds': cropBounds!.map((k, v) => MapEntry(k, v.toJson())),
      if (farmerCostsByCrop != null && farmerCostsByCrop!.isNotEmpty)
        'farmer_costs_by_crop': farmerCostsByCrop!.map(
          (k, list) => MapEntry(k, list.map((e) => e.toJson()).toList()),
        ),
      if (farmerPricesByCrop != null && farmerPricesByCrop!.isNotEmpty)
        'farmer_prices_by_crop': farmerPricesByCrop!.map((k, v) => MapEntry(k, v.toJson())),
      'preferences': preferences.toJson(),
      if (observationDate != null) 'observation_date': _formatDateOnly(observationDate),
    };
  }
}

// ---------------------------------------------------------------------------
// Response DTOs
// ---------------------------------------------------------------------------

class ProvenanceObservation {
  final dynamic value;
  final String unit;
  final String? source;
  final String? sourceId;
  final String? region;
  final String? applicableSeason;
  final DateTime? observationDate;
  final String dataQuality;
  final String missingStatus;
  final dynamic originalValue;
  final String? originalUnit;
  final String? conversionMethod;
  final String? notes;

  const ProvenanceObservation({
    this.value,
    required this.unit,
    this.source,
    this.sourceId,
    this.region,
    this.applicableSeason,
    this.observationDate,
    required this.dataQuality,
    required this.missingStatus,
    this.originalValue,
    this.originalUnit,
    this.conversionMethod,
    this.notes,
  });

  bool get isAvailable => missingStatus == 'AVAILABLE' && value != null;

  factory ProvenanceObservation.fromJson(Map<String, dynamic> json) {
    return ProvenanceObservation(
      value: json['value'],
      unit: json['unit'] as String? ?? '',
      source: json['source'] as String?,
      sourceId: json['source_id'] as String?,
      region: json['region'] as String?,
      applicableSeason: json['applicable_season'] as String?,
      observationDate: _parseDateOrDateTime(json['observation_date']),
      dataQuality: json['data_quality'] as String? ?? 'UNAVAILABLE',
      missingStatus: json['missing_status'] as String? ?? 'NOT_PROVIDED',
      originalValue: json['original_value'],
      originalUnit: json['original_unit'] as String?,
      conversionMethod: json['conversion_method'] as String?,
      notes: json['notes'] as String?,
    );
  }
}

class MissingInput {
  final String code;

  const MissingInput(this.code);

  String get displayLabel => code
      .replaceAll('_', ' ')
      .split(' ')
      .where((w) => w.isNotEmpty)
      .map((w) => '${w[0].toUpperCase()}${w.substring(1)}')
      .join(' ');
}

class FarmContextSummary {
  final int? authorizedFarmerProfileId;
  final String state;
  final String district;
  final String? taluk;
  final String? season;
  final int? plantingMonth;
  final int? maxDurationDays;
  final double farmAreaHa;
  final String farmAreaUnit;
  final double originalFarmArea;
  final String originalAreaUnit;
  final List<String> evaluatedCrops;
  final String riskPreference;
  final bool allowScaleOfFinanceEstimates;
  final bool allowValidatedForecast;
  final bool includeConditionalCrops;
  final String waterScope;
  final String budgetScope;
  final List<String> climateScopesProvided;

  const FarmContextSummary({
    this.authorizedFarmerProfileId,
    required this.state,
    required this.district,
    this.taluk,
    this.season,
    this.plantingMonth,
    this.maxDurationDays,
    required this.farmAreaHa,
    this.farmAreaUnit = 'ha',
    required this.originalFarmArea,
    required this.originalAreaUnit,
    this.evaluatedCrops = const [],
    this.riskPreference = 'BALANCED',
    this.allowScaleOfFinanceEstimates = false,
    this.allowValidatedForecast = false,
    this.includeConditionalCrops = false,
    this.waterScope = 'unspecified',
    this.budgetScope = 'unspecified',
    this.climateScopesProvided = const [],
  });

  factory FarmContextSummary.fromJson(Map<String, dynamic> json) {
    return FarmContextSummary(
      authorizedFarmerProfileId: _toIntOrNull(json['authorized_farmer_profile_id']),
      state: json['state'] as String? ?? '',
      district: json['district'] as String? ?? '',
      taluk: json['taluk'] as String?,
      season: json['season'] as String?,
      plantingMonth: _toIntOrNull(json['planting_month']),
      maxDurationDays: _toIntOrNull(json['max_duration_days']),
      farmAreaHa: _toDoubleOrNull(json['farm_area_ha']) ?? 0.0,
      farmAreaUnit: json['farm_area_unit'] as String? ?? 'ha',
      originalFarmArea: _toDoubleOrNull(json['original_farm_area']) ?? 0.0,
      originalAreaUnit: json['original_area_unit'] as String? ?? 'ha',
      evaluatedCrops: _toStringList(json['evaluated_crops']),
      riskPreference: json['risk_preference'] as String? ?? 'BALANCED',
      allowScaleOfFinanceEstimates: json['allow_scale_of_finance_estimates'] as bool? ?? false,
      allowValidatedForecast: json['allow_validated_forecast'] as bool? ?? false,
      includeConditionalCrops: json['include_conditional_crops'] as bool? ?? false,
      waterScope: json['water_scope'] as String? ?? 'unspecified',
      budgetScope: json['budget_scope'] as String? ?? 'unspecified',
      climateScopesProvided: _toStringList(json['climate_scopes_provided']),
    );
  }
}

class ConstraintEvaluation {
  final String constraintName;
  final String category;
  final String outcome;
  final String reason;
  final dynamic observedValue;
  final dynamic threshold;
  final String? unit;
  final String? source;

  const ConstraintEvaluation({
    required this.constraintName,
    required this.category,
    required this.outcome,
    required this.reason,
    this.observedValue,
    this.threshold,
    this.unit,
    this.source,
  });

  factory ConstraintEvaluation.fromJson(Map<String, dynamic> json) {
    return ConstraintEvaluation(
      constraintName: json['constraint_name'] as String? ?? '',
      category: json['category'] as String? ?? '',
      outcome: json['outcome'] as String? ?? '',
      reason: json['reason'] as String? ?? '',
      observedValue: json['observed_value'],
      threshold: json['threshold'],
      unit: json['unit'] as String?,
      source: json['source'] as String?,
    );
  }
}

class CropFeasibilityResult {
  final String cropId;
  final String cropName;
  final String status;
  final double? feasibleMaxAreaHa;
  final List<ConstraintEvaluation> hardFailures;
  final List<ConstraintEvaluation> conditionalRequirements;
  final List<ConstraintEvaluation> passedConstraints;
  final List<ConstraintEvaluation> unknownConstraints;
  final List<String> missingInputs;
  final List<String> reasons;
  final double? suitabilityScore;
  final String? suitabilityGrade;
  final String evidenceConfidence;

  const CropFeasibilityResult({
    required this.cropId,
    required this.cropName,
    required this.status,
    this.feasibleMaxAreaHa,
    this.hardFailures = const [],
    this.conditionalRequirements = const [],
    this.passedConstraints = const [],
    this.unknownConstraints = const [],
    this.missingInputs = const [],
    this.reasons = const [],
    this.suitabilityScore,
    this.suitabilityGrade,
    this.evidenceConfidence = 'INSUFFICIENT',
  });

  static List<ConstraintEvaluation> _parseChecks(dynamic raw) {
    if (raw is! List) return const [];
    return raw
        .whereType<Map<String, dynamic>>()
        .map(ConstraintEvaluation.fromJson)
        .toList();
  }

  factory CropFeasibilityResult.fromJson(Map<String, dynamic> json) {
    return CropFeasibilityResult(
      cropId: json['crop_id'] as String? ?? '',
      cropName: json['crop_name'] as String? ?? '',
      status: json['status'] as String? ?? 'INSUFFICIENT_DATA',
      feasibleMaxAreaHa: _toDoubleOrNull(json['feasible_max_area_ha']),
      hardFailures: _parseChecks(json['hard_failures']),
      conditionalRequirements: _parseChecks(json['conditional_requirements']),
      passedConstraints: _parseChecks(json['passed_constraints']),
      unknownConstraints: _parseChecks(json['unknown_constraints']),
      missingInputs: _toStringList(json['missing_inputs']),
      reasons: _toStringList(json['reasons']),
      suitabilityScore: _toDoubleOrNull(json['suitability_score']),
      suitabilityGrade: json['suitability_grade'] as String?,
      evidenceConfidence: json['evidence_confidence'] as String? ?? 'INSUFFICIENT',
    );
  }
}

class CriterionScoreItem {
  final String criterionId;
  final String criterionName;
  final String direction;
  final double weight;
  final dynamic rawValue;
  final String? rawUnit;
  final double? normalizedScore;
  final double? weightedContribution;
  final String evidenceStatus;
  final String? sourceProvenance;
  final String? missingDataReason;
  final String explanation;

  const CriterionScoreItem({
    required this.criterionId,
    required this.criterionName,
    required this.direction,
    required this.weight,
    this.rawValue,
    this.rawUnit,
    this.normalizedScore,
    this.weightedContribution,
    required this.evidenceStatus,
    this.sourceProvenance,
    this.missingDataReason,
    this.explanation = '',
  });

  factory CriterionScoreItem.fromJson(Map<String, dynamic> json) {
    return CriterionScoreItem(
      criterionId: json['criterion_id'] as String? ?? '',
      criterionName: json['criterion_name'] as String? ?? '',
      direction: json['direction'] as String? ?? 'higher_is_better',
      weight: _toDoubleOrNull(json['weight']) ?? 0.0,
      rawValue: json['raw_value'],
      rawUnit: json['raw_unit'] as String?,
      normalizedScore: _toDoubleOrNull(json['normalized_score']),
      weightedContribution: _toDoubleOrNull(json['weighted_contribution']),
      evidenceStatus: json['evidence_status'] as String? ?? 'MISSING',
      sourceProvenance: json['source_provenance'] as String?,
      missingDataReason: json['missing_data_reason'] as String?,
      explanation: json['explanation'] as String? ?? '',
    );
  }
}

class FinancialSummarySnapshot {
  final String financialStatus;
  final double? expectedRevenueInr;
  final double? cultivationInvestmentInr;
  final double? totalCostsInr;
  final double? costPerHaInr;
  final double? expectedNetReturnInr;
  final double? expectedNetReturnPerHaInr;
  final double? conservativeReturnInr;
  final double? optimisticReturnInr;
  final double? roiPercentage;
  final double? breakEvenPricePerUnit;
  final String? priceUnit;
  final double? expectedPriceInrPerTonne;
  final String forecastStatus;
  final Map<String, dynamic> priceEvidence;
  final String? forecastModelVersion;
  final List<String> forecastLimitations;

  const FinancialSummarySnapshot({
    required this.financialStatus,
    this.expectedRevenueInr,
    this.cultivationInvestmentInr,
    this.totalCostsInr,
    this.costPerHaInr,
    this.expectedNetReturnInr,
    this.expectedNetReturnPerHaInr,
    this.conservativeReturnInr,
    this.optimisticReturnInr,
    this.roiPercentage,
    this.breakEvenPricePerUnit,
    this.priceUnit,
    this.expectedPriceInrPerTonne,
    this.forecastStatus = 'unavailable',
    this.priceEvidence = const {},
    this.forecastModelVersion,
    this.forecastLimitations = const [],
  });

  factory FinancialSummarySnapshot.fromJson(Map<String, dynamic> json) {
    return FinancialSummarySnapshot(
      financialStatus: json['financial_status'] as String? ?? 'unavailable',
      expectedRevenueInr: _toDoubleOrNull(json['expected_revenue_inr']),
      cultivationInvestmentInr: _toDoubleOrNull(json['cultivation_investment_inr']),
      totalCostsInr: _toDoubleOrNull(json['total_costs_inr']),
      costPerHaInr: _toDoubleOrNull(json['cost_per_ha_inr']),
      expectedNetReturnInr: _toDoubleOrNull(json['expected_net_return_inr']),
      expectedNetReturnPerHaInr: _toDoubleOrNull(json['expected_net_return_per_ha_inr']),
      conservativeReturnInr: _toDoubleOrNull(json['conservative_return_inr']),
      optimisticReturnInr: _toDoubleOrNull(json['optimistic_return_inr']),
      roiPercentage: _toDoubleOrNull(json['roi_percentage']),
      breakEvenPricePerUnit: _toDoubleOrNull(json['break_even_price_per_unit']),
      priceUnit: json['price_unit'] as String?,
      expectedPriceInrPerTonne: _toDoubleOrNull(json['expected_price_inr_per_tonne']),
      forecastStatus: json['forecast_status'] as String? ?? 'unavailable',
      priceEvidence: Map.unmodifiable(json),
      forecastModelVersion: json['forecast_model_version'] as String?,
      forecastLimitations: _toStringList(json['forecast_limitations']),
    );
  }
}

class RiskAssessmentBreakdown {
  final double? expectedReturnInr;
  final double? conservativeReturnInr;
  final double? optimisticReturnInr;
  final double? downsideSpreadInr;
  final double? priceVolatilityCvPct;
  final double? riskSafetyScore;
  final List<String> risks;
  final String disclaimer;

  const RiskAssessmentBreakdown({
    this.expectedReturnInr,
    this.conservativeReturnInr,
    this.optimisticReturnInr,
    this.downsideSpreadInr,
    this.priceVolatilityCvPct,
    this.riskSafetyScore,
    this.risks = const [],
    this.disclaimer = '',
  });

  factory RiskAssessmentBreakdown.fromJson(Map<String, dynamic> json) {
    return RiskAssessmentBreakdown(
      expectedReturnInr: _toDoubleOrNull(json['expected_return_inr']),
      conservativeReturnInr: _toDoubleOrNull(json['conservative_return_inr']),
      optimisticReturnInr: _toDoubleOrNull(json['optimistic_return_inr']),
      downsideSpreadInr: _toDoubleOrNull(json['downside_spread_inr']),
      priceVolatilityCvPct: _toDoubleOrNull(json['price_volatility_cv_pct']),
      riskSafetyScore: _toDoubleOrNull(json['risk_safety_score']),
      risks: _toStringList(json['risks']),
      disclaimer: json['disclaimer'] as String? ?? '',
    );
  }
}

class RankedCropRecommendation {
  final String cropId;
  final String cropName;
  final String canonicalMarketName;
  final String feasibilityStatus;
  final String recommendationTier;
  final int priorityRank;
  final double? totalScore;
  final double observedWeightedSum;
  final double evidenceCoveragePct;
  final bool meetsEvidenceThreshold;
  final bool isProvisional;
  final String evidenceQuality;
  final List<CriterionScoreItem> criterionScores;
  final FinancialSummarySnapshot financialSummary;
  final RiskAssessmentBreakdown riskAssessment;
  final CropFeasibilityResult feasibility;
  final List<String> reasons;
  final List<String> risks;
  final List<String> missingInputs;
  final List<String> qualificationWarnings;
  final String rankExplanation;

  const RankedCropRecommendation({
    required this.cropId,
    required this.cropName,
    required this.canonicalMarketName,
    required this.feasibilityStatus,
    required this.recommendationTier,
    required this.priorityRank,
    this.totalScore,
    required this.observedWeightedSum,
    required this.evidenceCoveragePct,
    required this.meetsEvidenceThreshold,
    required this.isProvisional,
    required this.evidenceQuality,
    this.criterionScores = const [],
    required this.financialSummary,
    required this.riskAssessment,
    required this.feasibility,
    this.reasons = const [],
    this.risks = const [],
    this.missingInputs = const [],
    this.qualificationWarnings = const [],
    this.rankExplanation = '',
  });

  factory RankedCropRecommendation.fromJson(Map<String, dynamic> json) {
    final rawCriteria = json['criterion_scores'] as List<dynamic>? ?? const [];
    return RankedCropRecommendation(
      cropId: json['crop_id'] as String? ?? '',
      cropName: json['crop_name'] as String? ?? '',
      canonicalMarketName: json['canonical_market_name'] as String? ?? '',
      feasibilityStatus: json['feasibility_status'] as String? ?? '',
      recommendationTier: json['recommendation_tier'] as String? ?? 'PRIMARY_RANKED',
      priorityRank: _toIntOrNull(json['priority_rank']) ?? 1,
      totalScore: _toDoubleOrNull(json['total_score']),
      observedWeightedSum: _toDoubleOrNull(json['observed_weighted_sum']) ?? 0.0,
      evidenceCoveragePct: _toDoubleOrNull(json['evidence_coverage_pct']) ?? 0.0,
      meetsEvidenceThreshold: json['meets_evidence_threshold'] as bool? ?? false,
      isProvisional: json['is_provisional'] as bool? ?? true,
      evidenceQuality: json['evidence_quality'] as String? ?? 'INSUFFICIENT',
      criterionScores: rawCriteria
          .whereType<Map<String, dynamic>>()
          .map(CriterionScoreItem.fromJson)
          .toList(),
      financialSummary: FinancialSummarySnapshot.fromJson(
        _asMap(json['financial_summary']),
      ),
      riskAssessment: RiskAssessmentBreakdown.fromJson(
        _asMap(json['risk_assessment']),
      ),
      feasibility: CropFeasibilityResult.fromJson(
        _asMap(json['feasibility']),
      ),
      reasons: _toStringList(json['reasons']),
      risks: _toStringList(json['risks']),
      missingInputs: _toStringList(json['missing_inputs']),
      qualificationWarnings: _toStringList(json['qualification_warnings']),
      rankExplanation: json['rank_explanation'] as String? ?? '',
    );
  }
}

typedef ConditionalCropRecommendation = RankedCropRecommendation;

class ExcludedCrop {
  final String cropId;
  final String cropName;
  final String feasibilityStatus;
  final List<String> exclusionReasons;
  final List<String> missingInputs;
  final CropFeasibilityResult? feasibility;

  const ExcludedCrop({
    required this.cropId,
    required this.cropName,
    required this.feasibilityStatus,
    this.exclusionReasons = const [],
    this.missingInputs = const [],
    this.feasibility,
  });

  factory ExcludedCrop.fromJson(Map<String, dynamic> json) {
    final rawFeas = _asMapOrNull(json['feasibility']);
    return ExcludedCrop(
      cropId: json['crop_id'] as String? ?? '',
      cropName: json['crop_name'] as String? ?? '',
      feasibilityStatus: json['feasibility_status'] as String? ?? '',
      exclusionReasons: _toStringList(json['exclusion_reasons']),
      missingInputs: _toStringList(json['missing_inputs']),
      feasibility: rawFeas != null ? CropFeasibilityResult.fromJson(rawFeas) : null,
    );
  }
}

class MCDAWeightConfig {
  final String weightsVersion;
  final bool isProvisional;
  final String provisionalNotice;
  final double agroClimaticSuitability;
  final double waterSuitability;
  final double marketOpportunity;
  final double expectedNetReturn;
  final double cultivationCostSuitability;
  final double productionAndPriceRisk;
  final double marketAccessibility;

  const MCDAWeightConfig({
    this.weightsVersion = '',
    this.isProvisional = true,
    this.provisionalNotice = '',
    this.agroClimaticSuitability = 0.25,
    this.waterSuitability = 0.15,
    this.marketOpportunity = 0.15,
    this.expectedNetReturn = 0.20,
    this.cultivationCostSuitability = 0.10,
    this.productionAndPriceRisk = 0.10,
    this.marketAccessibility = 0.05,
  });

  Map<String, double> asMap() => {
        'Agro-Climatic': agroClimaticSuitability,
        'Water': waterSuitability,
        'Market Opportunity': marketOpportunity,
        'Net Return': expectedNetReturn,
        'Cost Suitability': cultivationCostSuitability,
        'Risk': productionAndPriceRisk,
        'Accessibility': marketAccessibility,
      };

  factory MCDAWeightConfig.fromJson(Map<String, dynamic> json) {
    return MCDAWeightConfig(
      weightsVersion: json['weights_version'] as String? ?? '',
      isProvisional: json['is_provisional'] as bool? ?? true,
      provisionalNotice: json['provisional_notice'] as String? ?? '',
      agroClimaticSuitability: _toDoubleOrNull(json['agro_climatic_suitability']) ?? 0.25,
      waterSuitability: _toDoubleOrNull(json['water_suitability']) ?? 0.15,
      marketOpportunity: _toDoubleOrNull(json['market_opportunity']) ?? 0.15,
      expectedNetReturn: _toDoubleOrNull(json['expected_net_return']) ?? 0.20,
      cultivationCostSuitability:
          _toDoubleOrNull(json['cultivation_cost_suitability']) ?? 0.10,
      productionAndPriceRisk: _toDoubleOrNull(json['production_and_price_risk']) ?? 0.10,
      marketAccessibility: _toDoubleOrNull(json['market_accessibility']) ?? 0.05,
    );
  }
}

class RankingSensitivityScenario {
  final String scenarioName;
  final String description;
  final Map<String, double> weights;
  final List<String> rankedCropIds;
  final Map<String, double?> scoresByCrop;
  final String? topCropId;
  final Map<String, int> rankChangesFromBaseline;

  const RankingSensitivityScenario({
    required this.scenarioName,
    this.description = '',
    this.weights = const {},
    this.rankedCropIds = const [],
    this.scoresByCrop = const {},
    this.topCropId,
    this.rankChangesFromBaseline = const {},
  });

  factory RankingSensitivityScenario.fromJson(Map<String, dynamic> json) {
    final rawW = _asMap(json['weights']);
    final parsedW = <String, double>{};
    for (final e in rawW.entries) {
      final v = _toDoubleOrNull(e.value);
      if (v != null) parsedW[e.key] = v;
    }

    final rawScores = _asMap(json['scores_by_crop']);
    final parsedScores = <String, double?>{};
    for (final e in rawScores.entries) {
      parsedScores[e.key] = _toDoubleOrNull(e.value);
    }

    final rawChanges = _asMap(json['rank_changes_from_baseline']);
    final parsedChanges = <String, int>{};
    for (final e in rawChanges.entries) {
      final v = _toIntOrNull(e.value);
      if (v != null) parsedChanges[e.key] = v;
    }

    return RankingSensitivityScenario(
      scenarioName: json['scenario_name'] as String? ?? '',
      description: json['description'] as String? ?? '',
      weights: parsedW,
      rankedCropIds: _toStringList(json['ranked_crop_ids']),
      scoresByCrop: parsedScores,
      topCropId: json['top_crop_id'] as String?,
      rankChangesFromBaseline: parsedChanges,
    );
  }
}

class RankingSensitivityAnalysis {
  final String? baselineTopCropId;
  final int scenarioCount;
  final List<RankingSensitivityScenario> scenarios;
  final double? topRankStabilityRatio;
  final String rankStabilityLabel;
  final List<String> driverCriteriaForRankChanges;
  final String methodologyNote;

  const RankingSensitivityAnalysis({
    this.baselineTopCropId,
    this.scenarioCount = 0,
    this.scenarios = const [],
    this.topRankStabilityRatio,
    this.rankStabilityLabel = 'NOT_APPLICABLE',
    this.driverCriteriaForRankChanges = const [],
    this.methodologyNote = '',
  });

  factory RankingSensitivityAnalysis.fromJson(Map<String, dynamic> json) {
    final rawScenarios = json['scenarios'] as List<dynamic>? ?? const [];
    return RankingSensitivityAnalysis(
      baselineTopCropId: json['baseline_top_crop_id'] as String?,
      scenarioCount: _toIntOrNull(json['scenario_count']) ?? 0,
      scenarios: rawScenarios
          .map(_asMapOrNull)
          .whereType<Map<String, dynamic>>()
          .map(RankingSensitivityScenario.fromJson)
          .toList(),
      topRankStabilityRatio: _toDoubleOrNull(json['top_rank_stability_ratio']),
      rankStabilityLabel: json['rank_stability_label'] as String? ?? 'NOT_APPLICABLE',
      driverCriteriaForRankChanges: _toStringList(json['driver_criteria_for_rank_changes']),
      methodologyNote: json['methodology_note'] as String? ?? '',
    );
  }
}

class CropRankingResponse {
  final String rankingEngineVersion;
  final MCDAWeightConfig? weightConfiguration;
  final double minimumEvidenceThresholdPct;
  final List<RankedCropRecommendation> primaryRankedCrops;
  final List<ConditionalCropRecommendation> conditionalRankedCrops;
  final List<ExcludedCrop> excludedCrops;
  final String? recommendedCropId;
  final String recommendationSummary;
  final RankingSensitivityAnalysis? sensitivityAnalysis;
  final String disclaimer;

  const CropRankingResponse({
    required this.rankingEngineVersion,
    this.weightConfiguration,
    this.minimumEvidenceThresholdPct = 65.0,
    this.primaryRankedCrops = const [],
    this.conditionalRankedCrops = const [],
    this.excludedCrops = const [],
    this.recommendedCropId,
    this.recommendationSummary = '',
    this.sensitivityAnalysis,
    this.disclaimer = '',
  });

  factory CropRankingResponse.fromJson(Map<String, dynamic> json) {
    final rawPrimary = json['primary_ranked_crops'] as List<dynamic>? ?? const [];
    final rawConditional = json['conditional_ranked_crops'] as List<dynamic>? ?? const [];
    final rawExcluded = json['excluded_crops'] as List<dynamic>? ?? const [];
    final rawWeights = _asMapOrNull(json['weight_configuration']);
    final rawSens = _asMapOrNull(json['sensitivity_analysis']);
    return CropRankingResponse(
      rankingEngineVersion: json['ranking_engine_version'] as String? ?? '',
      weightConfiguration:
          rawWeights != null ? MCDAWeightConfig.fromJson(rawWeights) : null,
      minimumEvidenceThresholdPct:
          _toDoubleOrNull(json['minimum_evidence_threshold_pct']) ?? 65.0,
      primaryRankedCrops: rawPrimary
          .map(_asMapOrNull)
          .whereType<Map<String, dynamic>>()
          .map(RankedCropRecommendation.fromJson)
          .toList(),
      conditionalRankedCrops: rawConditional
          .map(_asMapOrNull)
          .whereType<Map<String, dynamic>>()
          .map(RankedCropRecommendation.fromJson)
          .toList(),
      excludedCrops: rawExcluded
          .map(_asMapOrNull)
          .whereType<Map<String, dynamic>>()
          .map(ExcludedCrop.fromJson)
          .toList(),
      recommendedCropId: json['recommended_crop_id'] as String?,
      recommendationSummary: json['recommendation_summary'] as String? ?? '',
      sensitivityAnalysis:
          rawSens != null ? RankingSensitivityAnalysis.fromJson(rawSens) : null,
      disclaimer: json['disclaimer'] as String? ?? '',
    );
  }
}

class CropAllocation {
  final String cropId;
  final String cropName;
  final String canonicalMarketName;
  final String feasibilityStatus;
  final int? mcdaRank;
  final double? mcdaScore;
  final String? mcdaEvidenceQuality;
  final double allocatedAreaHa;
  final double allocatedPctOfFarm;
  final String areaUnit;
  final bool mustPlant;
  final double expectedNetReturnPerHaInr;
  final double expectedTotalNetReturnInr;
  final double cultivationCostPerHaInr;
  final double totalCultivationCostInr;
  final double? netIrrigationRequirementM3PerHa;
  final double? totalIrrigationWaterM3;
  final double? conservativeTotalNetReturnInr;
  final double? optimisticTotalNetReturnInr;
  final String forecastStatus;
  final bool portfolioDependent;
  final List<String> portfolioDependencyReasons;
  final String allocationExplanation;

  const CropAllocation({
    required this.cropId,
    required this.cropName,
    required this.canonicalMarketName,
    required this.feasibilityStatus,
    this.mcdaRank,
    this.mcdaScore,
    this.mcdaEvidenceQuality,
    required this.allocatedAreaHa,
    required this.allocatedPctOfFarm,
    this.areaUnit = 'ha',
    this.mustPlant = false,
    required this.expectedNetReturnPerHaInr,
    required this.expectedTotalNetReturnInr,
    required this.cultivationCostPerHaInr,
    required this.totalCultivationCostInr,
    this.netIrrigationRequirementM3PerHa,
    this.totalIrrigationWaterM3,
    this.conservativeTotalNetReturnInr,
    this.optimisticTotalNetReturnInr,
    this.forecastStatus = 'unavailable',
    this.portfolioDependent = false,
    this.portfolioDependencyReasons = const [],
    this.allocationExplanation = '',
  });

  factory CropAllocation.fromJson(Map<String, dynamic> json) {
    return CropAllocation(
      cropId: json['crop_id'] as String? ?? '',
      cropName: json['crop_name'] as String? ?? '',
      canonicalMarketName: json['canonical_market_name'] as String? ?? '',
      feasibilityStatus: json['feasibility_status'] as String? ?? '',
      mcdaRank: _toIntOrNull(json['mcda_rank']),
      mcdaScore: _toDoubleOrNull(json['mcda_score']),
      mcdaEvidenceQuality: json['mcda_evidence_quality'] as String?,
      allocatedAreaHa: _toDoubleOrNull(json['allocated_area_ha']) ?? 0.0,
      allocatedPctOfFarm: _toDoubleOrNull(json['allocated_pct_of_farm']) ?? 0.0,
      areaUnit: json['area_unit'] as String? ?? 'ha',
      mustPlant: json['must_plant'] as bool? ?? false,
      expectedNetReturnPerHaInr: _toDoubleOrNull(json['expected_net_return_per_ha_inr']) ?? 0.0,
      expectedTotalNetReturnInr: _toDoubleOrNull(json['expected_total_net_return_inr']) ?? 0.0,
      cultivationCostPerHaInr: _toDoubleOrNull(json['cultivation_cost_per_ha_inr']) ?? 0.0,
      totalCultivationCostInr: _toDoubleOrNull(json['total_cultivation_cost_inr']) ?? 0.0,
      netIrrigationRequirementM3PerHa:
          _toDoubleOrNull(json['net_irrigation_requirement_m3_per_ha']),
      totalIrrigationWaterM3: _toDoubleOrNull(json['total_irrigation_water_m3']),
      conservativeTotalNetReturnInr: _toDoubleOrNull(json['conservative_total_net_return_inr']),
      optimisticTotalNetReturnInr: _toDoubleOrNull(json['optimistic_total_net_return_inr']),
      forecastStatus: json['forecast_status'] as String? ?? 'unavailable',
      portfolioDependent: json['portfolio_dependent'] as bool? ?? false,
      portfolioDependencyReasons: _toStringList(json['portfolio_dependency_reasons']),
      allocationExplanation: json['allocation_explanation'] as String? ?? '',
    );
  }
}

class AllocationConstraintSummary {
  final String constraintName;
  final bool enforced;
  final String unit;
  final String? areaScope;
  final double? limitValue;
  final double? usedValue;
  final double? slackValue;
  final double? utilizationPct;
  final String? omissionReason;
  final String? notes;

  const AllocationConstraintSummary({
    required this.constraintName,
    required this.enforced,
    required this.unit,
    this.areaScope,
    this.limitValue,
    this.usedValue,
    this.slackValue,
    this.utilizationPct,
    this.omissionReason,
    this.notes,
  });

  factory AllocationConstraintSummary.fromJson(Map<String, dynamic> json) {
    return AllocationConstraintSummary(
      constraintName: json['constraint_name'] as String? ?? '',
      enforced: json['enforced'] as bool? ?? false,
      unit: json['unit'] as String? ?? '',
      areaScope: json['area_scope'] as String?,
      limitValue: _toDoubleOrNull(json['limit_value']),
      usedValue: _toDoubleOrNull(json['used_value']),
      slackValue: _toDoubleOrNull(json['slack_value']),
      utilizationPct: _toDoubleOrNull(json['utilization_pct']),
      omissionReason: json['omission_reason'] as String?,
      notes: json['notes'] as String?,
    );
  }
}

typedef EnforcedConstraint = AllocationConstraintSummary;
typedef OmittedConstraint = AllocationConstraintSummary;

class IndependentConstraintCheck {
  final String checkName;
  final bool passed;
  final bool enforced;
  final double recomputedLhs;
  final double? limitRhs;
  final String unit;
  final String detail;

  const IndependentConstraintCheck({
    required this.checkName,
    required this.passed,
    required this.enforced,
    required this.recomputedLhs,
    this.limitRhs,
    required this.unit,
    required this.detail,
  });

  factory IndependentConstraintCheck.fromJson(Map<String, dynamic> json) {
    return IndependentConstraintCheck(
      checkName: json['check_name'] as String? ?? '',
      passed: json['passed'] as bool? ?? false,
      enforced: json['enforced'] as bool? ?? false,
      recomputedLhs: _toDoubleOrNull(json['recomputed_lhs']) ?? 0.0,
      limitRhs: _toDoubleOrNull(json['limit_rhs']),
      unit: json['unit'] as String? ?? '',
      detail: json['detail'] as String? ?? '',
    );
  }
}

class IndependentValidation {
  final bool isValid;
  final double recomputedAllocatedAreaHa;
  final double recomputedUnusedAreaHa;
  final double recomputedTotalCostInr;
  final double? recomputedTotalWaterM3;
  final double recomputedExpectedNetReturnInr;
  final double? solverReportedObjectiveInr;
  final List<IndependentConstraintCheck> checks;
  final List<String> violations;

  const IndependentValidation({
    required this.isValid,
    required this.recomputedAllocatedAreaHa,
    required this.recomputedUnusedAreaHa,
    required this.recomputedTotalCostInr,
    this.recomputedTotalWaterM3,
    required this.recomputedExpectedNetReturnInr,
    this.solverReportedObjectiveInr,
    this.checks = const [],
    this.violations = const [],
  });

  factory IndependentValidation.fromJson(Map<String, dynamic> json) {
    final rawChecks = json['checks'] as List<dynamic>? ?? const [];
    return IndependentValidation(
      isValid: json['is_valid'] as bool? ?? false,
      recomputedAllocatedAreaHa: _toDoubleOrNull(json['recomputed_allocated_area_ha']) ?? 0.0,
      recomputedUnusedAreaHa: _toDoubleOrNull(json['recomputed_unused_area_ha']) ?? 0.0,
      recomputedTotalCostInr: _toDoubleOrNull(json['recomputed_total_cost_inr']) ?? 0.0,
      recomputedTotalWaterM3: _toDoubleOrNull(json['recomputed_total_water_m3']),
      recomputedExpectedNetReturnInr:
          _toDoubleOrNull(json['recomputed_expected_net_return_inr']) ?? 0.0,
      solverReportedObjectiveInr: _toDoubleOrNull(json['solver_reported_objective_inr']),
      checks: rawChecks
          .whereType<Map<String, dynamic>>()
          .map(IndependentConstraintCheck.fromJson)
          .toList(),
      violations: _toStringList(json['violations']),
    );
  }
}

class ScenarioReturnSummary {
  final bool available;
  final int cropsWithScenarios;
  final int cropsWithoutScenarios;
  final double? conservativeTotalNetReturnInr;
  final double? expectedTotalNetReturnInr;
  final double? optimisticTotalNetReturnInr;
  final String disclaimer;

  const ScenarioReturnSummary({
    required this.available,
    this.cropsWithScenarios = 0,
    this.cropsWithoutScenarios = 0,
    this.conservativeTotalNetReturnInr,
    this.expectedTotalNetReturnInr,
    this.optimisticTotalNetReturnInr,
    this.disclaimer = '',
  });

  factory ScenarioReturnSummary.fromJson(Map<String, dynamic> json) {
    return ScenarioReturnSummary(
      available: json['available'] as bool? ?? false,
      cropsWithScenarios: _toIntOrNull(json['crops_with_scenarios']) ?? 0,
      cropsWithoutScenarios: _toIntOrNull(json['crops_without_scenarios']) ?? 0,
      conservativeTotalNetReturnInr: _toDoubleOrNull(json['conservative_total_net_return_inr']),
      expectedTotalNetReturnInr: _toDoubleOrNull(json['expected_total_net_return_inr']),
      optimisticTotalNetReturnInr: _toDoubleOrNull(json['optimistic_total_net_return_inr']),
      disclaimer: json['disclaimer'] as String? ?? '',
    );
  }
}

class AllocationSensitivityResult {
  final String scenarioName;
  final String description;
  final String solverStatus;
  final double farmAreaHa;
  final double allocatedAreaHa;
  final double unusedAreaHa;
  final double? expectedNetReturnInr;
  final Map<String, double> allocationsByCropHa;
  final List<String> warnings;

  const AllocationSensitivityResult({
    required this.scenarioName,
    required this.description,
    required this.solverStatus,
    required this.farmAreaHa,
    required this.allocatedAreaHa,
    required this.unusedAreaHa,
    this.expectedNetReturnInr,
    this.allocationsByCropHa = const {},
    this.warnings = const [],
  });

  factory AllocationSensitivityResult.fromJson(Map<String, dynamic> json) {
    final rawAllocs = json['allocations_by_crop_ha'] as Map<String, dynamic>? ?? const {};
    final parsedAllocs = <String, double>{};
    for (final e in rawAllocs.entries) {
      final v = _toDoubleOrNull(e.value);
      if (v != null) parsedAllocs[e.key] = v;
    }
    return AllocationSensitivityResult(
      scenarioName: json['scenario_name'] as String? ?? '',
      description: json['description'] as String? ?? '',
      solverStatus: json['solver_status'] as String? ?? '',
      farmAreaHa: _toDoubleOrNull(json['farm_area_ha']) ?? 0.0,
      allocatedAreaHa: _toDoubleOrNull(json['allocated_area_ha']) ?? 0.0,
      unusedAreaHa: _toDoubleOrNull(json['unused_area_ha']) ?? 0.0,
      expectedNetReturnInr: _toDoubleOrNull(json['expected_net_return_inr']),
      allocationsByCropHa: parsedAllocs,
      warnings: _toStringList(json['warnings']),
    );
  }
}

class SensitivityAnalysis {
  final double? baselineObjectiveInr;
  final int scenarioCount;
  final List<AllocationSensitivityResult> scenarios;
  final List<String> omittedScenarios;
  final String disclaimer;

  const SensitivityAnalysis({
    this.baselineObjectiveInr,
    this.scenarioCount = 0,
    this.scenarios = const [],
    this.omittedScenarios = const [],
    this.disclaimer = '',
  });

  factory SensitivityAnalysis.fromJson(Map<String, dynamic> json) {
    final rawScenarios = json['scenarios'] as List<dynamic>? ?? const [];
    return SensitivityAnalysis(
      baselineObjectiveInr: _toDoubleOrNull(json['baseline_objective_inr']),
      scenarioCount: _toIntOrNull(json['scenario_count']) ?? 0,
      scenarios: rawScenarios
          .whereType<Map<String, dynamic>>()
          .map(AllocationSensitivityResult.fromJson)
          .toList(),
      omittedScenarios: _toStringList(json['omitted_scenarios']),
      disclaimer: json['disclaimer'] as String? ?? '',
    );
  }
}

class ExcludedAllocationCrop {
  final String cropId;
  final String cropName;
  final String feasibilityStatus;
  final double allocatedAreaHa;
  final String areaUnit;
  final String exclusionCategory;
  final List<String> reasons;
  final List<String> missingInputs;

  const ExcludedAllocationCrop({
    required this.cropId,
    required this.cropName,
    required this.feasibilityStatus,
    this.allocatedAreaHa = 0.0,
    this.areaUnit = 'ha',
    required this.exclusionCategory,
    this.reasons = const [],
    this.missingInputs = const [],
  });

  factory ExcludedAllocationCrop.fromJson(Map<String, dynamic> json) {
    return ExcludedAllocationCrop(
      cropId: json['crop_id'] as String? ?? '',
      cropName: json['crop_name'] as String? ?? '',
      feasibilityStatus: json['feasibility_status'] as String? ?? '',
      allocatedAreaHa: _toDoubleOrNull(json['allocated_area_ha']) ?? 0.0,
      areaUnit: json['area_unit'] as String? ?? 'ha',
      exclusionCategory: json['exclusion_category'] as String? ?? 'INSUFFICIENT_DATA',
      reasons: _toStringList(json['reasons']),
      missingInputs: _toStringList(json['missing_inputs']),
    );
  }
}

class FarmAllocationResponse {
  final String allocationEngineVersion;
  final String solverName;
  final String solverMethod;
  final String solverStatus;
  final String solverMessage;
  final double solverRuntimeMs;
  final bool usesBinaryVariables;
  final bool isConditionalScenario;
  final bool usesPortfolioBlending;
  final String objectiveDefinition;
  final double? objectiveValueInr;
  final double farmAreaHa;
  final String farmAreaUnit;
  final double allocatedAreaHa;
  final double unusedAreaHa;
  final double totalCultivationCostInr;
  final double? totalIrrigationWaterM3;
  final bool waterOptimizationAvailable;
  final bool budgetOptimizationEnforced;
  final List<CropAllocation> cropAllocations;
  final List<ExcludedAllocationCrop> excludedCrops;
  final List<ExcludedAllocationCrop> conditionalCropsSeparated;
  final List<EnforcedConstraint> enforcedConstraints;
  final List<OmittedConstraint> omittedConstraints;
  final IndependentValidation? independentValidation;
  final ScenarioReturnSummary? scenarioReturnSummary;
  final SensitivityAnalysis? sensitivityAnalysis;
  final List<String> missingInputs;
  final List<String> warnings;
  final String allocationSummary;
  final String disclaimer;

  const FarmAllocationResponse({
    required this.allocationEngineVersion,
    this.solverName = 'SciPy HiGHS',
    required this.solverMethod,
    required this.solverStatus,
    this.solverMessage = '',
    this.solverRuntimeMs = 0.0,
    this.usesBinaryVariables = false,
    this.isConditionalScenario = false,
    this.usesPortfolioBlending = false,
    this.objectiveDefinition = '',
    this.objectiveValueInr,
    required this.farmAreaHa,
    this.farmAreaUnit = 'ha',
    required this.allocatedAreaHa,
    required this.unusedAreaHa,
    required this.totalCultivationCostInr,
    this.totalIrrigationWaterM3,
    this.waterOptimizationAvailable = false,
    this.budgetOptimizationEnforced = false,
    this.cropAllocations = const [],
    this.excludedCrops = const [],
    this.conditionalCropsSeparated = const [],
    this.enforcedConstraints = const [],
    this.omittedConstraints = const [],
    this.independentValidation,
    this.scenarioReturnSummary,
    this.sensitivityAnalysis,
    this.missingInputs = const [],
    this.warnings = const [],
    this.allocationSummary = '',
    this.disclaimer = '',
  });

  factory FarmAllocationResponse.fromJson(Map<String, dynamic> json) {
    final rawCrops = json['crop_allocations'] as List<dynamic>? ?? const [];
    final rawExcluded = json['excluded_crops'] as List<dynamic>? ?? const [];
    final rawSeparated = json['conditional_crops_separated'] as List<dynamic>? ?? const [];
    final rawEnforced = json['enforced_constraints'] as List<dynamic>? ?? const [];
    final rawOmitted = json['omitted_constraints'] as List<dynamic>? ?? const [];
    final rawVal = _asMapOrNull(json['independent_validation']);
    final rawScen = _asMapOrNull(json['scenario_return_summary']);
    final rawSens = _asMapOrNull(json['sensitivity_analysis']);

    return FarmAllocationResponse(
      allocationEngineVersion: json['allocation_engine_version'] as String? ?? '',
      solverName: json['solver_name'] as String? ?? 'SciPy HiGHS',
      solverMethod: json['solver_method'] as String? ?? 'not_invoked',
      solverStatus: json['solver_status'] as String? ?? 'INSUFFICIENT_DATA',
      solverMessage: json['solver_message'] as String? ?? '',
      solverRuntimeMs: _toDoubleOrNull(json['solver_runtime_ms']) ?? 0.0,
      usesBinaryVariables: json['uses_binary_variables'] as bool? ?? false,
      isConditionalScenario: json['is_conditional_scenario'] as bool? ?? false,
      usesPortfolioBlending: json['uses_portfolio_blending'] as bool? ?? false,
      objectiveDefinition: json['objective_definition'] as String? ?? '',
      objectiveValueInr: _toDoubleOrNull(json['objective_value_inr']),
      farmAreaHa: _toDoubleOrNull(json['farm_area_ha']) ?? 0.0,
      farmAreaUnit: json['farm_area_unit'] as String? ?? 'ha',
      allocatedAreaHa: _toDoubleOrNull(json['allocated_area_ha']) ?? 0.0,
      unusedAreaHa: _toDoubleOrNull(json['unused_area_ha']) ?? 0.0,
      totalCultivationCostInr: _toDoubleOrNull(json['total_cultivation_cost_inr']) ?? 0.0,
      totalIrrigationWaterM3: _toDoubleOrNull(json['total_irrigation_water_m3']),
      waterOptimizationAvailable: json['water_optimization_available'] as bool? ?? false,
      budgetOptimizationEnforced: json['budget_optimization_enforced'] as bool? ?? false,
      cropAllocations: rawCrops
          .map(_asMapOrNull)
          .whereType<Map<String, dynamic>>()
          .map(CropAllocation.fromJson)
          .toList(),
      excludedCrops: rawExcluded
          .map(_asMapOrNull)
          .whereType<Map<String, dynamic>>()
          .map(ExcludedAllocationCrop.fromJson)
          .toList(),
      conditionalCropsSeparated: rawSeparated
          .map(_asMapOrNull)
          .whereType<Map<String, dynamic>>()
          .map(ExcludedAllocationCrop.fromJson)
          .toList(),
      enforcedConstraints: rawEnforced
          .whereType<Map<String, dynamic>>()
          .map(AllocationConstraintSummary.fromJson)
          .toList(),
      omittedConstraints: rawOmitted
          .whereType<Map<String, dynamic>>()
          .map(AllocationConstraintSummary.fromJson)
          .toList(),
      independentValidation: rawVal != null ? IndependentValidation.fromJson(rawVal) : null,
      scenarioReturnSummary: rawScen != null ? ScenarioReturnSummary.fromJson(rawScen) : null,
      sensitivityAnalysis: rawSens != null ? SensitivityAnalysis.fromJson(rawSens) : null,
      missingInputs: _toStringList(json['missing_inputs']),
      warnings: _toStringList(json['warnings']),
      allocationSummary: json['allocation_summary'] as String? ?? '',
      disclaimer: json['disclaimer'] as String? ?? '',
    );
  }
}

class DecisionPlanResponse {
  final String apiSchemaVersion;
  final String rankingEngineVersion;
  final String allocationEngineVersion;
  final String planStatus;
  final FarmContextSummary farmContext;
  final String? recommendedCropId;
  final CropRankingResponse ranking;
  final FarmAllocationResponse allocation;
  final Map<String, ProvenanceObservation> inputProvenance;
  final List<MissingInput> missingInputs;
  final List<String> warnings;
  final List<String> disclaimers;

  const DecisionPlanResponse({
    required this.apiSchemaVersion,
    required this.rankingEngineVersion,
    required this.allocationEngineVersion,
    required this.planStatus,
    required this.farmContext,
    this.recommendedCropId,
    required this.ranking,
    required this.allocation,
    this.inputProvenance = const {},
    this.missingInputs = const [],
    this.warnings = const [],
    this.disclaimers = const [],
  });

  factory DecisionPlanResponse.fromJson(Map<String, dynamic> json) {
    final rawProv = _asMap(json['input_provenance']);
    final parsedProv = <String, ProvenanceObservation>{};
    for (final entry in rawProv.entries) {
      final entryMap = _asMapOrNull(entry.value);
      if (entryMap != null) {
        parsedProv[entry.key] = ProvenanceObservation.fromJson(entryMap);
      }
    }

    return DecisionPlanResponse(
      apiSchemaVersion: json['api_schema_version'] as String? ?? '',
      rankingEngineVersion: json['ranking_engine_version'] as String? ?? '',
      allocationEngineVersion: json['allocation_engine_version'] as String? ?? '',
      planStatus: json['plan_status'] as String? ?? 'INSUFFICIENT_DATA',
      farmContext: FarmContextSummary.fromJson(_asMap(json['farm_context'])),
      recommendedCropId: json['recommended_crop_id'] as String?,
      ranking: CropRankingResponse.fromJson(_asMap(json['ranking'])),
      allocation: FarmAllocationResponse.fromJson(_asMap(json['allocation'])),
      inputProvenance: parsedProv,
      missingInputs: _toStringList(json['missing_inputs']).map(MissingInput.new).toList(),
      warnings: _toStringList(json['warnings']),
      disclaimers: _toStringList(json['disclaimers']),
    );
  }
}
