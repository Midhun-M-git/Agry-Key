import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:http/http.dart' as http;
import '../core/api_config.dart';
import 'token_service.dart';
import '../utils/http_json.dart';

class ApiException implements Exception {
  final int? statusCode;
  final String message;
  final List<String> validationErrors;
  final bool isNetworkError;
  final bool isAuthenticationError;

  const ApiException({
    this.statusCode,
    required this.message,
    this.validationErrors = const [],
    this.isNetworkError = false,
    this.isAuthenticationError = false,
  });

  bool get isNotFound => statusCode == 404;
  bool get isForbidden => statusCode == 403;
  bool get isConflict => statusCode == 409;
  bool get isValidationError => statusCode == 422;

  @override
  String toString() => message;
}

class ApiService {
  static const Duration defaultTimeout = Duration(seconds: 15);
  static const Duration decisionPlanningTimeout = Duration(seconds: 30);

  // Start the service while the farmer chooses a language. No tokens or
  // location are sent and startup never waits on the network.
  static Future<void> warmUp() async {
    final client = _client();
    try {
      await client
          .head(Uri.parse('${ApiConfig.baseUrl}/api/v1/health/liveness'))
          .timeout(const Duration(seconds: 90));
    } catch (_) {
      // The first foreground request handles connectivity and recovery.
    } finally {
      _closeIfOwned(client);
    }
  }

  /// Optional HTTP client override for unit tests.
  static http.Client? clientOverride;

  /// Optional callback invoked when session refresh fails and user must re-authenticate.
  static void Function()? onSessionExpired;

  /// Optional mock hook used by legacy onboarding widget tests.
  static Future<Map<String, dynamic>> Function(Map<String, dynamic> payload)?
      mockSaveFarmOnboarding;

  static http.Client? _sharedClient;

  static http.Client _client() =>
      clientOverride ?? (_sharedClient ??= http.Client());

  static void _closeIfOwned(http.Client client) {
    // Shared keep-alive client is intentionally reused across requests to avoid
    // repeated TLS handshakes on slow rural mobile networks.
  }

  /// Core HTTP client interceptor handling configurable timeouts and automated JWT token refresh on 401.
  static Future<http.Response> requestWithAuth({
    required String method,
    required Uri uri,
    Map<String, String>? headers,
    dynamic body,
    Duration timeout = defaultTimeout,
  }) async {
    final reqHeaders = <String, String>{...(headers ?? {})};
    reqHeaders['Content-Type'] ??= 'application/json';

    final token = await TokenService.getAccessToken();
    if (token != null && token.isNotEmpty) {
      reqHeaders['Authorization'] = 'Bearer $token';
    }

    http.Response response =
        await _sendRaw(method, uri, reqHeaders, body, timeout: timeout);

    // Intercept 401 Unauthorized for single-flight token refresh and retry exactly once
    if (response.statusCode == 401) {
      final newToken = await TokenService.refreshTokens();
      if (newToken != null && newToken.isNotEmpty) {
        reqHeaders['Authorization'] = 'Bearer $newToken';
        response =
            await _sendRaw(method, uri, reqHeaders, body, timeout: timeout);
        if (response.statusCode == 401) {
          await TokenService.logout();
          onSessionExpired?.call();
        }
      } else {
        await TokenService.logout();
        onSessionExpired?.call();
      }
    }

    return response;
  }

  /// Sends an authenticated JSON request and parses FastAPI / Pydantic errors into [ApiException].
  /// HTTP 200 domain outcomes (e.g., INFEASIBLE, INSUFFICIENT_DATA, SOLVER_ERROR) are returned normally.
  static Future<Map<String, dynamic>> requestJson({
    required String method,
    required String endpoint,
    Map<String, String>? headers,
    dynamic body,
    Duration timeout = defaultTimeout,
  }) async {
    final uri = Uri.parse('${ApiConfig.baseUrl}$endpoint');
    final http.Response response;
    try {
      response = await requestWithAuth(
        method: method,
        uri: uri,
        headers: headers,
        body: body,
        timeout: timeout,
      );
    } on TimeoutException {
      throw const ApiException(
        message:
            'Request timed out while contacting the Agry-Key server. Please try again.',
        isNetworkError: true,
      );
    } on SocketException {
      throw const ApiException(
        message:
            'Unable to reach the Agry-Key server. Please check your internet connection.',
        isNetworkError: true,
      );
    } on http.ClientException catch (e) {
      throw ApiException(
        message: 'Network communication error: ${e.message}',
        isNetworkError: true,
      );
    }

    if (response.statusCode >= 200 && response.statusCode < 300) {
      try {
        final decoded = decodeJsonUtf8(response);
        if (decoded is Map<String, dynamic>) {
          return decoded;
        }
        throw ApiException(
          statusCode: response.statusCode,
          message: 'Unexpected server response format.',
        );
      } catch (e) {
        if (e is ApiException) rethrow;
        throw ApiException(
          statusCode: response.statusCode,
          message: 'Failed to parse server response.',
        );
      }
    }

    throw parseHttpError(response);
  }

  /// Parses FastAPI HTTP errors and Pydantic 422 validation arrays into a typed [ApiException].
  static ApiException parseHttpError(http.Response response) {
    final status = response.statusCode;
    final validationErrors = <String>[];
    String message = _defaultMessageForStatus(status);

    try {
      final decoded = decodeJsonUtf8(response);
      if (decoded is Map<String, dynamic>) {
        final detail = decoded['detail'];
        if (detail is String && detail.trim().isNotEmpty) {
          message = detail.trim();
        } else if (detail is List) {
          for (final item in detail) {
            if (item is Map<String, dynamic>) {
              final locRaw = item['loc'];
              final locList = locRaw is List
                  ? locRaw
                      .where((e) => e != 'body')
                      .map((e) => e.toString())
                      .toList()
                  : <String>[];
              final msg = item['msg']?.toString() ?? 'Invalid value';
              final formatted =
                  locList.isNotEmpty ? '${locList.join('.')}: $msg' : msg;
              validationErrors.add(formatted);
            } else if (item != null) {
              validationErrors.add(item.toString());
            }
          }
          if (validationErrors.isNotEmpty) {
            message = validationErrors.join('\n');
          }
        } else if (decoded['message'] is String &&
            (decoded['message'] as String).trim().isNotEmpty) {
          message = (decoded['message'] as String).trim();
        }
      }
    } catch (_) {
      if (response.body.trim().isNotEmpty && status >= 500) {
        message = _defaultMessageForStatus(status);
      }
    }

    return ApiException(
      statusCode: status,
      message: message,
      validationErrors: validationErrors,
      isAuthenticationError: status == 401,
    );
  }

  static String _defaultMessageForStatus(int statusCode) {
    switch (statusCode) {
      case 401:
        return 'Your session has expired. Please sign in again.';
      case 403:
        return 'You do not have permission to access farmer decision features.';
      case 404:
        return 'Requested farm profile was not found.';
      case 409:
        return 'Existing farm records conflict with this update.';
      case 422:
        return 'Please check the highlighted input fields and try again.';
      default:
        return statusCode >= 500
            ? 'Server error ($statusCode). Please try again later.'
            : 'Request failed with status $statusCode.';
    }
  }

  static Future<http.Response> _sendRaw(
    String method,
    Uri uri,
    Map<String, String> headers,
    dynamic body, {
    Duration timeout = defaultTimeout,
  }) async {
    final encodedBody =
        (body != null && body is! String) ? jsonEncode(body) : body as String?;
    final client = _client();
    try {
      switch (method.toUpperCase()) {
        case 'POST':
          return await client
              .post(uri, headers: headers, body: encodedBody)
              .timeout(timeout);
        case 'PUT':
          return await client
              .put(uri, headers: headers, body: encodedBody)
              .timeout(timeout);
        case 'PATCH':
          return await client
              .patch(uri, headers: headers, body: encodedBody)
              .timeout(timeout);
        case 'DELETE':
          return await client
              .delete(uri, headers: headers, body: encodedBody)
              .timeout(timeout);
        case 'GET':
        default:
          final response =
              await client.get(uri, headers: headers).timeout(timeout);
          if (method.toUpperCase() == 'GET' &&
              const {502, 503, 504}.contains(response.statusCode) &&
              !response.headers.containsKey('retry-after')) {
            await Future<void>.delayed(const Duration(milliseconds: 700));
            return await client.get(uri, headers: headers).timeout(timeout);
          }
          return response;
      }
    } finally {
      _closeIfOwned(client);
    }
  }

  /// Convenience GET helper with auto refresh
  static Future<Map<String, dynamic>> get(String endpoint,
      {bool requireAuth = true}) async {
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}$endpoint');
      final response = requireAuth
          ? await requestWithAuth(method: 'GET', uri: uri)
          : await _sendRaw('GET', uri, {}, null);

      if (response.statusCode >= 200 && response.statusCode < 300) {
        return decodeJsonUtf8(response) as Map<String, dynamic>;
      }
      return {
        "success": false,
        "status_code": response.statusCode,
        "message": response.body,
      };
    } catch (e) {
      return {"success": false, "message": e.toString()};
    }
  }

  /// Convenience POST helper with auto refresh
  static Future<Map<String, dynamic>> post(
    String endpoint, {
    dynamic body,
    bool requireAuth = true,
  }) async {
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}$endpoint');
      final response = requireAuth
          ? await requestWithAuth(method: 'POST', uri: uri, body: body)
          : await http.post(
              uri,
              headers: {'Content-Type': 'application/json'},
              body: body != null ? jsonEncode(body) : null,
            );

      if (response.statusCode >= 200 && response.statusCode < 300) {
        return decodeJsonUtf8(response) as Map<String, dynamic>;
      }
      return {
        "success": false,
        "status_code": response.statusCode,
        "message": response.body,
      };
    } catch (e) {
      return {"success": false, "message": e.toString()};
    }
  }

  // SEND OTP
  static Future<Map<String, dynamic>> sendOtp(String phoneNumber) async {
    try {
      final response = await http
          .post(
            Uri.parse('${ApiConfig.baseUrl}/api/v1/auth/request-otp'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({"phone_number": phoneNumber}),
          )
          .timeout(const Duration(seconds: 15));

      final data = decodeJsonUtf8(response);
      if (response.statusCode >= 200 && response.statusCode < 300) {
        return {
          "success": true,
          "message": data["message"] ??
              "Verification code sent to your mobile number.",
          if (data["development_otp"] is String)
            "development_otp": data["development_otp"],
        };
      }
      return {
        "success": false,
        "message": data["detail"] ??
            data["message"] ??
            "Failed to send verification code. Please try again.",
      };
    } catch (e) {
      return {
        "success": false,
        "message":
            "Unable to connect to Agry-Key server. Please check your internet connection.",
      };
    }
  }

  // VERIFY OTP
  static Future<Map<String, dynamic>> verifyOtp({
    required String phoneNumber,
    required String otpCode,
  }) async {
    try {
      final response = await http
          .post(
            Uri.parse('${ApiConfig.baseUrl}/api/v1/auth/verify-otp'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({
              "phone_number": phoneNumber,
              "otp": otpCode,
            }),
          )
          .timeout(const Duration(seconds: 15));

      final data = decodeJsonUtf8(response);
      if (response.statusCode >= 200 && response.statusCode < 300) {
        return {
          "success": true,
          "message": data["message"] ?? "Verified successfully",
          "is_new_user": data["is_new_user"] ?? false,
          "access_token": data["access_token"],
          "refresh_token": data["refresh_token"],
          "user": data["user"],
        };
      }
      return {
        "success": false,
        "message": data["detail"] ??
            data["message"] ??
            "Invalid or expired verification code.",
      };
    } catch (e) {
      return {
        "success": false,
        "message":
            "Unable to connect to Agry-Key server. Please check your internet connection.",
      };
    }
  }

  // LOGIN
  static Future<Map<String, dynamic>> login({
    required String phoneNumber,
    required String password,
  }) async {
    try {
      final response = await http.post(
        Uri.parse(
          '${ApiConfig.baseUrl}/api/v1/auth/login',
        ),
        headers: {
          'Content-Type': 'application/json',
        },
        body: jsonEncode({
          "phone_number": phoneNumber,
          "password": password,
        }),
      );

      if (response.statusCode == 200 || response.statusCode == 201) {
        return decodeJsonUtf8(response);
      }

      return {
        "success": false,
        "message": "Login failed",
      };
    } catch (e) {
      return {
        "success": false,
        "message": e.toString(),
      };
    }
  }

  // REGISTER
  static Future<Map<String, dynamic>> register({
    required String phoneNumber,
    required String password,
    required String otp,
    required String fullName,
    required String role,
    required String preferredLanguage,
  }) async {
    try {
      final response = await http
          .post(
            Uri.parse(
              '${ApiConfig.baseUrl}/api/v1/auth/register',
            ),
            headers: {
              'Content-Type': 'application/json',
            },
            body: jsonEncode({
              "phone_number": phoneNumber,
              "password": password,
              "otp": otp,
              "full_name": fullName,
              "role": role,
              "preferred_language": preferredLanguage,
            }),
          )
          .timeout(const Duration(seconds: 20));

      final data = decodeJsonUtf8(response);
      if (response.statusCode == 200 || response.statusCode == 201) {
        return {...data, "success": true};
      }

      return {
        "success": false,
        "message":
            data["detail"] is String ? data["detail"] : "Registration failed",
      };
    } catch (e) {
      return {
        "success": false,
        "message": e.toString(),
      };
    }
  }

  // GEO LANGUAGE DETECTION
  static Future<Map<String, dynamic>> reverseGeocode({
    required double latitude,
    required double longitude,
  }) async {
    final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/geo/reverse').replace(
      queryParameters: {
        'latitude': latitude.toString(),
        'longitude': longitude.toString(),
      },
    );
    final response = await _sendRaw('GET', uri, {}, null);
    if (response.statusCode != 200) {
      throw ApiException(
        statusCode: response.statusCode,
        message: 'Address lookup is temporarily unavailable',
      );
    }
    return decodeJsonUtf8(response) as Map<String, dynamic>;
  }

  static Future<List<Map<String, dynamic>>> searchPlaces(String query) async {
    final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/geo/search')
        .replace(queryParameters: {'query': query});
    try {
      final response = await _sendRaw('GET', uri, {}, null);
      if (response.statusCode == 200) {
        final payload = decodeJsonUtf8(response) as Map<String, dynamic>;
        final results = payload['results'] as List<dynamic>? ?? const [];
        return results
            .whereType<Map<String, dynamic>>()
            .toList(growable: false);
      }
      if (response.statusCode < 500) {
        throw ApiException(
            statusCode: response.statusCode,
            message: 'Place search is temporarily unavailable');
      }
    } on ApiException {
      rethrow;
    } on Exception {
      // A public place name can still be resolved by the weather geocoder.
    }
    final name = query.trim();
    if (name.length < 2 ||
        name.length > 70 ||
        !RegExp(r'^[\p{L}\p{M} .-]+$', unicode: true).hasMatch(name)) {
      throw const ApiException(
          message: 'Search with only a town or village name.');
    }
    // Never forward session headers, coordinates, phone numbers or street addresses.
    final lookup = Uri.https('geocoding-api.open-meteo.com', '/v1/search',
        {'name': name, 'countryCode': 'IN', 'count': '5', 'language': 'en'});
    final response = await _sendRaw('GET', lookup, {}, null,
        timeout: const Duration(seconds: 6));
    if (response.statusCode != 200) {
      throw const ApiException(
          message: 'Place search is temporarily unavailable');
    }
    final data = decodeJsonUtf8(response) as Map<String, dynamic>;
    final choices = <Map<String, dynamic>>[];
    for (final place in (data['results'] as List? ?? []).whereType<Map>()) {
      final lat = place['latitude'], lon = place['longitude'];
      final town = place['name'],
          district = place['admin2'],
          state = place['admin1'];
      if (place['country_code'] != 'IN' ||
          lat is! num ||
          lon is! num ||
          !lat.isFinite ||
          !lon.isFinite ||
          lat < 6 ||
          lat > 38 ||
          lon < 68 ||
          lon > 98 ||
          town is! String ||
          district is! String ||
          state is! String ||
          town.trim().isEmpty ||
          district.trim().isEmpty ||
          state.trim().isEmpty ||
          !(place['feature_code'] ?? '').toString().startsWith('PPL')) {
        continue;
      }
      choices.add({
        'locality': town,
        'district': district,
        'state': state,
        'latitude': lat,
        'longitude': lon,
        'formatted_address':
            '$town, $district, $state · GeoNames via Open-Meteo',
        'source': 'Open-Meteo / GeoNames'
      });
    }
    return choices;
  }

  static Future<Map<String, dynamic>> detectLanguage({
    required double latitude,
    required double longitude,
  }) async {
    try {
      final response = await http.post(
        Uri.parse(
          '${ApiConfig.baseUrl}/api/v1/geo/detect-language',
        ),
        headers: {
          'Content-Type': 'application/json',
        },
        body: jsonEncode({
          "latitude": latitude,
          "longitude": longitude,
        }),
      );

      if (response.statusCode == 200) {
        return decodeJsonUtf8(response);
      }

      return {
        "success": false,
        "message": "Location detection failed",
      };
    } catch (e) {
      return {
        "success": false,
        "message": e.toString(),
      };
    }
  }

  // UI TRANSLATIONS
  static Future<Map<String, dynamic>> getTranslations(
    String languageCode,
  ) async {
    try {
      final response = await _sendRaw(
          'GET',
          Uri.parse(
            '${ApiConfig.baseUrl}/api/v1/i18n/translations?lang=$languageCode',
          ),
          {},
          null);

      if (response.statusCode == 200) {
        return decodeJsonUtf8(response);
      }

      return {
        "success": false,
        "message": "Translation fetch failed",
      };
    } catch (e) {
      return {
        "success": false,
        "message": e.toString(),
      };
    }
  }

  // FARM ONBOARDING (Authenticated with refresh + safe error handling)
  static Future<Map<String, dynamic>> saveFarmOnboarding(
    Map<String, dynamic> farmData,
  ) async {
    if (mockSaveFarmOnboarding != null) {
      return mockSaveFarmOnboarding!(farmData);
    }
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/onboarding/farm');
      final response = await requestWithAuth(
        method: 'POST',
        uri: uri,
        body: farmData,
      );

      Map<String, dynamic>? decoded;
      try {
        final raw = decodeJsonUtf8(response);
        if (raw is Map<String, dynamic>) {
          decoded = raw;
        }
      } catch (_) {}

      if (response.statusCode >= 200 && response.statusCode < 300) {
        if (decoded == null) {
          return {
            "success": false,
            "status_code": response.statusCode,
            "message": "Invalid server response while saving farm profile.",
          };
        }
        return {
          ...decoded,
          "success": true,
        };
      }

      final serverMsg =
          decoded?["detail"]?.toString() ?? decoded?["message"]?.toString();
      final fallbackMsg = response.statusCode == 401
          ? "Session expired. Please log in again."
          : "Failed to save farm profile (HTTP ${response.statusCode}). Please try again.";
      return {
        "success": false,
        "status_code": response.statusCode,
        "message": (serverMsg != null && serverMsg.isNotEmpty)
            ? serverMsg
            : fallbackMsg,
      };
    } on TimeoutException {
      return {
        "success": false,
        "message":
            "Request timed out while saving farm profile. Please try again.",
      };
    } catch (_) {
      return {
        "success": false,
        "message":
            "Unable to connect to Agry-Key server. Please check your internet connection.",
      };
    }
  }

  // FARM ONBOARDING (Legacy explicit-token helper preserved for compatibility)
  static Future<Map<String, dynamic>> submitFarmOnboarding({
    required String token,
    required Map<String, dynamic> farmData,
  }) async {
    try {
      final response = await http
          .post(
            Uri.parse(
              '${ApiConfig.baseUrl}/api/v1/onboarding/farm',
            ),
            headers: {
              'Content-Type': 'application/json',
              'Authorization': 'Bearer $token',
            },
            body: jsonEncode(farmData),
          )
          .timeout(const Duration(seconds: 20));

      if (response.statusCode == 200 || response.statusCode == 201) {
        return decodeJsonUtf8(response);
      }

      return {
        "success": false,
        "message": "Farm onboarding failed",
      };
    } catch (e) {
      return {
        "success": false,
        "message": e.toString(),
      };
    }
  }
}
