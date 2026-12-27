import 'dart:async';
import 'dart:convert';
import 'package:agrikey/models/decision_plan.dart';
import 'package:agrikey/models/farm.dart';
import 'package:agrikey/services/api_service.dart';
import 'package:agrikey/services/decision_service.dart';
import 'package:agrikey/services/token_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  const service = DecisionService();

  setUp(() async {
    SharedPreferences.setMockInitialValues({
      'access_token': 'initial-access-token',
      'refresh_token': 'initial-refresh-token',
    });
    ApiService.onSessionExpired = null;
  });

  tearDown(() {
    ApiService.clientOverride = null;
    ApiService.onSessionExpired = null;
    TokenService.clientOverride = null;
  });

  test(
      'backup search accepts only named Indian settlements without credentials',
      () async {
    ApiService.clientOverride = MockClient((request) async {
      if (request.url.path == '/api/v1/geo/search') {
        return http.Response('{}', 503);
      }
      expect(request.url.host, 'geocoding-api.open-meteo.com');
      expect(request.headers.containsKey('Authorization'), isFalse);
      expect(request.url.queryParameters['countryCode'], 'IN');
      final result = {
        'name': 'Palakkad',
        'country_code': 'IN',
        'latitude': 10.77,
        'longitude': 76.65,
        'admin1': 'Kerala',
        'admin2': 'Palakkad',
        'feature_code': 'PPL'
      };
      return http.Response(
          jsonEncode({
            'results': [
              result,
              {...result, 'country_code': 'LK'},
              {...result, 'latitude': -22},
              {...result, 'admin2': null},
              {...result, 'feature_code': 'ADM2'}
            ]
          }),
          200);
    });
    final found = await ApiService.searchPlaces('Palakkad');
    expect(found.single['district'], 'Palakkad');
    expect(found.single['state'], 'Kerala');
    await expectLater(ApiService.searchPlaces('Phone 9876543210'),
        throwsA(isA<ApiException>()));
  });

  test('liveness wake-up never carries user credentials', () async {
    var seen = false;
    ApiService.clientOverride = MockClient((request) async {
      seen = request.method == 'HEAD' &&
          request.url.path.endsWith('/health/liveness') &&
          !request.headers.containsKey('Authorization');
      throw TimeoutException('offline');
    });
    await ApiService.warmUp();
    expect(seen, isTrue);
  });

  test('temporary refresh failures preserve login and saved farm', () async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('farm_name', 'Test farm');
    ApiService.clientOverride =
        MockClient((_) async => http.Response('{}', 401));
    var expired = false;
    ApiService.onSessionExpired = () => expired = true;
    for (final status in [503, 429, 200]) {
      TokenService.clientOverride =
          MockClient((_) async => http.Response('{}', status));
      await expectLater(
          service.getSavedFarmProfile(), throwsA(isA<ApiException>()));
      expect(await TokenService.getRefreshToken(), 'initial-refresh-token');
      expect(prefs.getString('farm_name'), 'Test farm');
      expect(expired, isFalse);
    }
  });

  test('gateway recovery retries a read once and never resends a write',
      () async {
    final uri = Uri.parse('https://example.test/farm');
    for (final method in ['GET', 'POST', 'PUT', 'DELETE', 'PATCH']) {
      var calls = 0;
      ApiService.clientOverride = MockClient(
          (_) async => http.Response('{}', ++calls == 1 ? 503 : 200));
      final response =
          await ApiService.requestWithAuth(method: method, uri: uri);
      expect(calls, method == 'GET' ? 2 : 1);
      expect(response.statusCode, method == 'GET' ? 200 : 503);
    }
  });

  test(
      'autoRecommendCrops serializes budget, risk, and farmer not-applicable costs',
      () async {
    ApiService.clientOverride = MockClient((req) async {
      expect(req.method, 'POST');
      expect(req.url.path, '/api/v1/decision/auto-recommend');
      final body = jsonDecode(req.body) as Map<String, dynamic>;
      expect(body['budget_inr'], 25000.0);
      expect(body['allow_remote_soil'], true);
      expect(body['irrigation_available'], false);
      expect(body['risk_preference'], 'CONSERVATIVE');
      expect(body['farmer_costs_by_crop'], {
        'paddy': [
          {
            'category': 'packaging',
            'unit': 'INR/acre',
            'not_applicable': true,
          },
        ],
      });
      return http.Response(jsonEncode({'recommended_alternatives': []}), 200);
    });

    final result = await service.autoRecommendCrops(
      plotId: 5,
      remoteSoil: true,
      irrigationAvailable: false,
      district: 'Palakkad',
      state: 'Kerala',
      budgetInr: 25000.0,
      riskPreference: 'CONSERVATIVE',
      farmerCostsByCrop: {
        'paddy': const [
          FarmerCostItemInput(category: 'packaging', notApplicable: true),
        ],
      },
    );
    expect(result['recommended_alternatives'], isEmpty);
  });

  test('getSavedFarmProfile succeeds on 200 GET', () async {
    ApiService.clientOverride = MockClient((req) async {
      expect(req.method, 'GET');
      expect(req.url.path, '/api/v1/onboarding/farm');
      expect(req.headers['Authorization'], 'Bearer initial-access-token');
      return http.Response(
        jsonEncode({
          'farmer_profile_id': 99,
          'state': 'Kerala',
          'district': 'Palakkad',
          'plots': [],
          'total_acreage': 0.0,
          'total_area_ha': 0.0,
          'farm_area_complete': false,
          'warnings': [],
          'unit_counts': {'plots': 0},
        }),
        200,
      );
    });

    final profile = await service.getSavedFarmProfile();
    expect(profile.farmerProfileId, 99);
    expect(profile.state, 'Kerala');
  });

  test('saveFarmProfile succeeds on 200 POST', () async {
    ApiService.clientOverride = MockClient((req) async {
      expect(req.method, 'POST');
      expect(req.url.path, '/api/v1/onboarding/farm');
      return http.Response(
        jsonEncode({
          'status': 'success',
          'farmer_profile_id': 99,
          'configured_units': ['Crop Plot: 2.0 acres (ALLUVIAL soil)'],
          'summary_message': 'Saved 1 unit.',
        }),
        200,
      );
    });

    final res = await service.saveFarmProfile(
      FarmOnboardingRequestDto(
        state: 'Kerala',
        district: 'Palakkad',
        plots: [
          Plot(
              plotName: 'P1',
              acreage: 2.0,
              soilType: 'ALLUVIAL',
              waterSource: 'Canal')
        ],
      ),
    );
    expect(res.farmerProfileId, 99);
  });

  test('401 triggers refresh and retries exactly once', () async {
    var apiAttempts = 0;
    ApiService.clientOverride = MockClient((req) async {
      apiAttempts += 1;
      if (apiAttempts == 1) {
        return http.Response(jsonEncode({'detail': 'Expired'}), 401);
      }
      expect(req.headers['Authorization'], 'Bearer refreshed-access-token');
      return http.Response(
        jsonEncode({
          'farmer_profile_id': 5,
          'state': 'Kerala',
          'district': 'Palakkad',
          'plots': [],
          'farm_area_complete': false,
          'warnings': [],
          'unit_counts': {},
        }),
        200,
      );
    });

    TokenService.clientOverride = MockClient((req) async {
      expect(req.url.path, '/api/v1/auth/refresh');
      return http.Response(
        jsonEncode({
          'access_token': 'refreshed-access-token',
          'refresh_token': 'refreshed-refresh-token',
        }),
        200,
      );
    });

    final profile = await service.getSavedFarmProfile();
    expect(apiAttempts, 2);
    expect(profile.farmerProfileId, 5);
  });

  test(
      '401 with failed refresh logs out, signals expiration, and throws ApiException',
      () async {
    var expiredSignaled = false;
    ApiService.onSessionExpired = () => expiredSignaled = true;
    ApiService.clientOverride = MockClient((_) async {
      return http.Response(jsonEncode({'detail': 'Invalid token'}), 401);
    });
    TokenService.clientOverride = MockClient((_) async {
      return http.Response(jsonEncode({'detail': 'Refresh expired'}), 401);
    });

    await expectLater(
      service.getSavedFarmProfile(),
      throwsA(
        isA<ApiException>()
            .having((e) => e.statusCode, 'statusCode', 401)
            .having(
                (e) => e.isAuthenticationError, 'isAuthenticationError', true),
      ),
    );
    expect(expiredSignaled, isTrue);
    expect(await TokenService.getAccessToken(), isNull);
  });

  test(
      'maps 403, 404, 409, and 422 Pydantic validation details into ApiException',
      () async {
    for (final code in [403, 404, 409]) {
      ApiService.clientOverride = MockClient(
        (_) async => http.Response(jsonEncode({'detail': 'Error $code'}), code),
      );
      await expectLater(
        service.getSavedFarmProfile(),
        throwsA(
          isA<ApiException>()
              .having((e) => e.statusCode, 'statusCode', code)
              .having((e) => e.message, 'message', 'Error $code'),
        ),
      );
    }

    ApiService.clientOverride = MockClient(
      (_) async => http.Response(
        jsonEncode({
          'detail': [
            {
              'loc': ['body', 'plots', 0, 'acreage'],
              'msg': 'Input should be greater than 0',
            }
          ]
        }),
        422,
      ),
    );
    await expectLater(
      service.getSavedFarmProfile(),
      throwsA(
        isA<ApiException>()
            .having((e) => e.statusCode, 'statusCode', 422)
            .having((e) => e.validationErrors, 'validationErrors',
                contains('plots.0.acreage: Input should be greater than 0')),
      ),
    );
  });

  test('network timeout raises ApiException with isNetworkError=true',
      () async {
    ApiService.clientOverride = MockClient((_) async {
      throw TimeoutException('Timed out');
    });

    await expectLater(
      service.getSavedFarmProfile(),
      throwsA(
        isA<ApiException>()
            .having((e) => e.isNetworkError, 'isNetworkError', true),
      ),
    );
  });

  test(
      'createDecisionPlan returns HTTP 200 INFEASIBLE domain status without throwing',
      () async {
    ApiService.clientOverride = MockClient((req) async {
      expect(req.method, 'POST');
      expect(req.url.path, '/api/v1/decision/plan');
      return http.Response(
        jsonEncode({
          'api_schema_version': 'decision-api-v1.0',
          'ranking_engine_version': 'mcda-ranking-v1.0',
          'allocation_engine_version': 'allocation-v1.0',
          'plan_status': 'INFEASIBLE',
          'farm_context': {
            'authorized_farmer_profile_id': 9,
            'state': 'Kerala',
            'district': 'Palakkad',
            'farm_area_ha': 2.0,
            'original_farm_area': 2.0,
            'original_area_unit': 'ha',
          },
          'ranking': {
            'ranking_engine_version': 'mcda-ranking-v1.0',
            'primary_ranked_crops': [],
            'conditional_ranked_crops': [],
            'excluded_crops': [],
            'recommendation_summary': 'No feasible allocation.',
          },
          'allocation': {
            'allocation_engine_version': 'allocation-v1.0',
            'solver_method': 'scipy.optimize.linprog(highs)',
            'solver_status': 'INFEASIBLE',
            'farm_area_ha': 2.0,
            'allocated_area_ha': 0.0,
            'unused_area_ha': 2.0,
            'total_cultivation_cost_inr': 0.0,
            'crop_allocations': [],
          },
        }),
        200,
      );
    });

    final resp = await service.createDecisionPlan(
      const DecisionPlanRequest(
          state: 'Kerala', district: 'Palakkad', farmArea: 2.0),
    );
    expect(resp.planStatus, 'INFEASIBLE');
    expect(resp.allocation.solverStatus, 'INFEASIBLE');
  });
}
