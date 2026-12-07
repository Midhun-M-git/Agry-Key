import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/app_state.dart';
import '../models/decision_plan.dart';
import '../models/farm.dart';
import 'api_service.dart';
import 'token_service.dart';

class DecisionService {
  const DecisionService();

  /// Fetches the authenticated farmer's authoritative saved farm profile, plots, and latest SHC.
  Future<SavedFarmProfile> getSavedFarmProfile() async {
    final json = await ApiService.requestJson(
      method: 'GET',
      endpoint: '/api/v1/onboarding/farm',
      timeout: ApiService.defaultTimeout,
    );
    return SavedFarmProfile.fromJson(json);
  }

  /// Creates or updates the authenticated farmer's farm portfolio.
  Future<FarmOnboardingResult> saveFarmProfile(FarmOnboardingRequestDto request) async {
    final json = await ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/onboarding/farm',
      body: request.toJson(),
      timeout: ApiService.defaultTimeout,
    );
    return FarmOnboardingResult.fromJson(json);
  }

  /// Submits a validated decision-planning request using the 30-second solver timeout.
  /// HTTP 200 domain outcomes (`INFEASIBLE`, `INSUFFICIENT_DATA`, `SOLVER_ERROR`) are returned normally.
  Future<DecisionPlanResponse> createDecisionPlan(DecisionPlanRequest request) async {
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
  }) async {
    final body = <String, dynamic>{
      'location_source': locationSource,
      'area_unit': areaUnit,
      if (latitude != null) 'latitude': latitude,
      if (longitude != null) 'longitude': longitude,
      if (village != null && village.isNotEmpty) 'village': village,
      if (subDistrict != null && subDistrict.isNotEmpty) 'sub_district': subDistrict,
      if (district != null && district.isNotEmpty) 'district': district,
      if (state != null && state.isNotEmpty) 'state': state,
      if (geoType != null && geoType.isNotEmpty) 'geo_type': geoType,
      if (originalCrop != null && originalCrop.isNotEmpty) 'original_crop': originalCrop,
      if (season != null && season.isNotEmpty) 'season': season,
      if (farmArea != null && farmArea > 0) 'farm_area': farmArea,
      if (irrigationAvailable != null) 'irrigation_available': irrigationAvailable,
    };
    return ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/decision/auto-recommend',
      body: body,
      timeout: ApiService.decisionPlanningTimeout,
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
    final query = plotId != null ? '?plot_id=$plotId' : '';
    return ApiService.requestJson(
      method: 'GET',
      endpoint: '/api/v1/soil/resolve$query',
      timeout: ApiService.defaultTimeout,
    );
  }
}

final decisionServiceProvider = Provider<DecisionService>((ref) {
  return const DecisionService();
});

class SavedFarmProfileNotifier extends StateNotifier<AsyncValue<SavedFarmProfile?>> {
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
    AppState.farmerProfileId = profile.farmerProfileId;
    final stateName = (profile.state ?? '').trim();
    final districtName = (profile.district ?? '').trim();
    if (stateName.isNotEmpty || districtName.isNotEmpty) {
      _ref.read(locationProvider.notifier).update(
            userLocation: [districtName, stateName].where((s) => s.isNotEmpty).join(', '),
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
      'plots': profile.plots.map((p) => p.toJson()).toList(),
    };
    _ref.read(userProvider.notifier).update(
          farmName: profile.plots.isNotEmpty ? profile.plots.first.plotName : null,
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

final savedFarmProfileProvider =
    StateNotifierProvider<SavedFarmProfileNotifier, AsyncValue<SavedFarmProfile?>>((ref) {
  return SavedFarmProfileNotifier(ref, ref.watch(decisionServiceProvider));
});
