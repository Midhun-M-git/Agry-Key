import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/app_state.dart';
import '../models/decision_plan.dart';
import '../models/farm.dart';
import 'api_service.dart';
import 'farm_location.dart';
import 'token_service.dart';

class DataGapItem {
  final String field;
  final String reason;
  const DataGapItem({required this.field, required this.reason});
  factory DataGapItem.fromJson(Map<String, dynamic> j) =>
      DataGapItem(field: j['field'] as String, reason: j['reason'] as String);
}

class PlotAutoAnalyseResult {
  final String? soilType;
  final String? soilSource;
  final String? waterSource;
  final List<String> topCrops;
  final String? weatherZone;
  final double? annualRainfallMm;
  final double? meanAnnualTemperatureC;
  final double? meanWinterTemperatureC;
  final double? solarRadiationMjM2Day;
  final double? elevationM;
  final bool waterSourceIsInferred;
  final List<DataGapItem> dataGaps;

  const PlotAutoAnalyseResult({
    this.soilType,
    this.soilSource,
    this.waterSource,
    this.topCrops = const [],
    this.weatherZone,
    this.annualRainfallMm,
    this.meanAnnualTemperatureC,
    this.meanWinterTemperatureC,
    this.solarRadiationMjM2Day,
    this.elevationM,
    this.waterSourceIsInferred = false,
    this.dataGaps = const [],
  });

  factory PlotAutoAnalyseResult.fromJson(Map<String, dynamic> j) =>
      PlotAutoAnalyseResult(
        soilType: j['soil_type'] as String?,
        soilSource: j['soil_source'] as String?,
        waterSource: j['water_source'] as String?,
        topCrops: (j['top_crops'] as List<dynamic>? ?? []).cast<String>(),
        weatherZone: j['weather_zone'] as String?,
        annualRainfallMm: (j['annual_rainfall_mm'] as num?)?.toDouble(),
        meanAnnualTemperatureC:
            (j['mean_annual_temperature_c'] as num?)?.toDouble(),
        meanWinterTemperatureC:
            (j['mean_winter_temperature_c'] as num?)?.toDouble(),
        solarRadiationMjM2Day:
            (j['solar_radiation_mj_m2_day'] as num?)?.toDouble(),
        elevationM: (j['elevation_m'] as num?)?.toDouble(),
        waterSourceIsInferred: j['water_source_is_inferred'] as bool? ?? false,
        dataGaps: (j['data_gaps'] as List<dynamic>? ?? [])
            .map((e) => DataGapItem.fromJson(e as Map<String, dynamic>))
            .toList(),
      );
}

class DecisionService {
  const DecisionService();

  /// Fetches the authenticated farmer's authoritative saved farm profile, plots, and latest SHC.
  Future<SavedFarmProfile> getSavedFarmProfile() async {
    final json = await ApiService.requestJson(
      method: 'GET',
      endpoint: '/api/v1/onboarding/farm',
      timeout: ApiService.defaultTimeout,
    );
    return resolveFarmProfile(json);
  }

  /// Creates or updates the authenticated farmer's farm portfolio.
  Future<FarmOnboardingResult> saveFarmProfile(
      FarmOnboardingRequestDto request) async {
    final json = await ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/onboarding/farm',
      body: request.toJson(),
      timeout: ApiService.defaultTimeout,
    );
    return FarmOnboardingResult.fromJson(json);
  }

  /// Validates a polygon boundary on the backend and returns canonical WGS84 geodesic measurements.
  Future<PlotBoundaryMeasurementDto> validatePlotBoundary({
    required List<Map<String, double>> vertices,
    String measurementMethod = 'MANUAL_MAP',
  }) async {
    final json = await ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/onboarding/plots/validate',
      body: {
        'vertices': vertices,
        'measurement_method': measurementMethod,
      },
      timeout: ApiService.defaultTimeout,
    );
    return PlotBoundaryMeasurementDto.fromJson(json);
  }

  /// Saves or updates a mapped plot boundary without disturbing other farm units.
  Future<Plot> saveMappedPlot({
    int? plotId,
    required String plotName,
    String? soilType,
    String? waterSource,
    required List<Map<String, double>> vertices,
    String measurementMethod = 'MANUAL_MAP',
    String? measurementSource,
    Map<String, dynamic>? gpsAccuracyMetadata,
    required bool farmerConfirmed,
  }) async {
    final body = <String, dynamic>{
      if (plotId != null) 'plot_id': plotId,
      'plot_name': plotName,
      if (soilType != null && soilType.trim().isNotEmpty)
        'soil_type': soilType.trim(),
      if (waterSource != null && waterSource.trim().isNotEmpty)
        'water_source': waterSource.trim(),
      'vertices': vertices,
      'measurement_method': measurementMethod,
      if (measurementSource != null) 'measurement_source': measurementSource,
      if (gpsAccuracyMetadata != null)
        'gps_accuracy_metadata': gpsAccuracyMetadata,
      'farmer_confirmed': farmerConfirmed,
    };
    final json = await ApiService.requestJson(
      method: plotId != null ? 'PUT' : 'POST',
      endpoint: plotId != null
          ? '/api/v1/onboarding/plots/$plotId/boundary'
          : '/api/v1/onboarding/plots/mapped',
      body: body,
      timeout: ApiService.defaultTimeout,
    );
    return Plot.fromJson(json);
  }

  /// Calls the auto-analysis endpoint to infer soil type, water source,
  /// top crops and weather zone from coordinates and existing datasets.
  Future<PlotAutoAnalyseResult> autoAnalysePlot({
    required double centroidLat,
    required double centroidLon,
    required double areaAcres,
    required String district,
    required String state,
  }) async {
    final json = await ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/onboarding/plots/auto-analyse',
      body: {
        'centroid_lat': centroidLat,
        'centroid_lon': centroidLon,
        'area_acres': areaAcres,
        'district': district,
        'state': state,
      },
      timeout: ApiService.defaultTimeout,
    );
    return PlotAutoAnalyseResult.fromJson(json);
  }

  /// Fetches a single saved plot with its boundary polygon and measurement provenance.
  Future<Plot> getPlotBoundary(int plotId) async {
    final json = await ApiService.requestJson(
      method: 'GET',
      endpoint: '/api/v1/onboarding/plots/$plotId/boundary',
      timeout: ApiService.defaultTimeout,
    );
    return Plot.fromJson(json);
  }

  /// Persists whether a crop has already been sowed/grown on an owned plot.
  Future<Plot> updatePlotCropStatus(
    int plotId, {
    required bool cropSowed,
    String? currentCrop,
  }) async {
    final json = await ApiService.requestJson(
      method: 'PATCH',
      endpoint: '/api/v1/onboarding/plots/$plotId/crop-status',
      body: {
        'crop_sowed': cropSowed,
        if (cropSowed && currentCrop != null && currentCrop.trim().isNotEmpty)
          'current_crop': currentCrop.trim(),
      },
      timeout: ApiService.defaultTimeout,
    );
    return Plot.fromJson(json);
  }

  /// Recalculates area/perimeter from the saved boundary geometry on the backend.
  Future<Plot> recalculatePlotBoundary(int plotId,
      {bool persist = true}) async {
    final json = await ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/onboarding/plots/$plotId/recalculate',
      body: {'persist': persist},
      timeout: ApiService.defaultTimeout,
    );
    return Plot.fromJson(json);
  }

  /// Submits a validated decision-planning request using the 30-second solver timeout.
  /// HTTP 200 domain outcomes (`INFEASIBLE`, `INSUFFICIENT_DATA`, `SOLVER_ERROR`) are returned normally.
  Future<DecisionPlanResponse> createDecisionPlan(
      DecisionPlanRequest request) async {
    final json = await ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/decision/plan',
      body: request.toJson(),
      timeout: ApiService.decisionPlanningTimeout,
    );
    return DecisionPlanResponse.fromJson(json);
  }

  /// Runs location-driven automatic agricultural data lookup and profit-ranked crop recommendation.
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
    final body = <String, dynamic>{
      if (remoteSoil && plotId != null) 'allow_remote_soil': true,
      if (plotId != null) 'plot_id': plotId,
      'location_source': locationSource,
      'area_unit': areaUnit,
      if (latitude != null) 'latitude': latitude,
      if (longitude != null) 'longitude': longitude,
      if (village != null && village.isNotEmpty) 'village': village,
      if (subDistrict != null && subDistrict.isNotEmpty)
        'sub_district': subDistrict,
      if (district != null && district.isNotEmpty) 'district': district,
      if (state != null && state.isNotEmpty) 'state': state,
      if (geoType != null && geoType.isNotEmpty) 'geo_type': geoType,
      if (originalCrop != null && originalCrop.isNotEmpty)
        'original_crop': originalCrop,
      if (season != null && season.isNotEmpty) 'season': season,
      if (farmArea != null && farmArea > 0) 'farm_area': farmArea,
      if (irrigationAvailable != null)
        'irrigation_available': irrigationAvailable,
      if (budgetInr != null) 'budget_inr': budgetInr,
      'risk_preference': riskPreference,
      if (farmerCostsByCrop != null && farmerCostsByCrop.isNotEmpty)
        'farmer_costs_by_crop': farmerCostsByCrop.map(
          (crop, lines) =>
              MapEntry(crop, lines.map((line) => line.toJson()).toList()),
        ),
    };
    return ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/decision/auto-recommend',
      body: body,
      timeout: backgroundRefresh
          ? const Duration(seconds: 100)
          : ApiService.decisionPlanningTimeout,
    );
  }

  /// Fetches live dataset coverage, freshness, and provenance status (M6.4).
  Future<Map<String, dynamic>> getDataQualityStatus() async {
    return ApiService.requestJson(
      method: 'GET',
      endpoint: '/api/v1/data-quality/status',
      timeout: ApiService.defaultTimeout,
    );
  }

  /// Resolves authenticated farmer's soil properties and provenance (SHC -> Survey -> SoilGrids).
  Future<Map<String, dynamic>> getResolvedSoilProvenance({int? plotId}) async {
    final query = plotId == null ? '' : '&plot_id=$plotId';
    return ApiService.requestJson(
      method: 'GET',
      endpoint: '/api/v1/soil/resolve?allow_remote_soilgrids=true$query',
      timeout: ApiService.defaultTimeout,
    );
  }
}

final decisionServiceProvider = Provider<DecisionService>((ref) {
  return const DecisionService();
});

class SavedFarmProfileNotifier
    extends StateNotifier<AsyncValue<SavedFarmProfile?>> {
  final Ref _ref;
  final DecisionService _service;

  SavedFarmProfileNotifier(this._ref, this._service)
      : super(const AsyncValue.data(null));

  Future<SavedFarmProfile?> refresh() async {
    state = const AsyncValue.loading();
    try {
      final profile = await _service.getSavedFarmProfile();
      _syncAuthoritativeState(profile);
      state = AsyncValue.data(profile);
      return profile;
    } on ApiException catch (e, st) {
      if (e.isNotFound) {
        AppState.farmerProfileId = null;
        state = const AsyncValue.data(null);
        return null;
      }
      if (e.isAuthenticationError) {
        AppState.farmerProfileId = null;
      }
      state = AsyncValue.error(e, st);
      rethrow;
    } catch (e, st) {
      state = AsyncValue.error(e, st);
      rethrow;
    }
  }

  void clear() {
    AppState.farmerProfileId = null;
    state = const AsyncValue.data(null);
  }

  void _syncAuthoritativeState(SavedFarmProfile profile) {
    AppState.useFarm(profile);
    AppState.farmerProfileId = profile.farmerProfileId;
    final stateName = (profile.state ?? '').trim();
    final districtName = (profile.district ?? '').trim();
    if (stateName.isNotEmpty || districtName.isNotEmpty) {
      _ref.read(locationProvider.notifier).update(
            userLocation:
                [districtName, stateName].where((s) => s.isNotEmpty).join(', '),
            latitude: profile.latitude,
            longitude: profile.longitude,
            regionState: stateName.isNotEmpty ? stateName : null,
            district: districtName.isNotEmpty ? districtName : null,
          );
    }
    final payloadMap = <String, dynamic>{
      'farmer_profile_id': profile.farmerProfileId,
      'state': profile.state,
      'district': profile.district,
      'latitude': profile.latitude,
      'longitude': profile.longitude,
      ...FarmPortfolio(
              plots: profile.plots,
              livestock: profile.livestock,
              poultry: profile.poultry,
              aquaculture: profile.aquaculture)
          .toJson(),
    };
    _ref.read(userProvider.notifier).update(
          farmName:
              profile.plots.isNotEmpty ? profile.plots.first.plotName : null,
          farmPayload: payloadMap,
        );
    TokenService.saveUserDetails(
      state: stateName.isNotEmpty ? stateName : null,
      district: districtName.isNotEmpty ? districtName : null,
      latitude: profile.latitude,
      longitude: profile.longitude,
      farmPayload: payloadMap,
    );
  }
}

final savedFarmProfileProvider = StateNotifierProvider<SavedFarmProfileNotifier,
    AsyncValue<SavedFarmProfile?>>((ref) {
  return SavedFarmProfileNotifier(ref, ref.watch(decisionServiceProvider));
});
