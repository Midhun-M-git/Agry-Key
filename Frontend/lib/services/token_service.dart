import '../core/app_state.dart';
import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import '../core/api_config.dart';
import '../utils/http_json.dart';

class StoredSession {
  final String? accessToken;
  final String? refreshToken;
  final String language;
  final String role;
  final String phoneNumber;
  final String userName;
  final String userLocation;
  final String userOccupation;
  final String farmName;
  final String mainCrop;
  final String userCrop;
  final double latitude;
  final double longitude;
  final String state;
  final String district;
  final bool locationConfirmedByUser;
  final Map<String, dynamic> farmPayload;

  const StoredSession({
    this.accessToken,
    this.refreshToken,
    this.language = 'English',
    this.role = '',
    this.phoneNumber = '',
    this.userName = '',
    this.userLocation = '',
    this.userOccupation = '',
    this.farmName = '',
    this.mainCrop = '',
    this.userCrop = '',
    this.latitude = 0.0,
    this.longitude = 0.0,
    this.state = '',
    this.district = '',
    this.locationConfirmedByUser = false,
    this.farmPayload = const {},
  });

  bool get isAuthenticated =>
      accessToken != null && TokenService.isTokenValid(accessToken!);
}

class TokenService {
  static const googleAccountKey = 'google_returning_account';
  static const googleUserKey = 'google_farm_owner';
  static Future<void> prepareGoogleSession(
      int id, String phone, String name, String googleId) async {
    final prefs = await SharedPreferences.getInstance();
    if (prefs.getInt(googleUserKey) != id) {
      // Drop previous unscoped identity fields. FarmStore keys are owner scoped.
      for (final key in [
        _farmPayloadKey,
        _locationConfirmedKey,
        _userOccupationKey,
        _farmNameKey,
        _mainCropKey,
        _userCropKey,
        _latitudeKey,
        _longitudeKey,
        _userLocationKey,
        _stateKey,
        _districtKey
      ]) {
        await prefs.remove(key);
      }
      AppState.activeFarm = const LocationState();
      AppState.farmerProfileId = null;
      AppState.farmPayload = {};
    }
    await saveRole('FARMER');
    await saveUserDetails(phoneNumber: phone, userName: name);
    await prefs.setInt(googleUserKey, id);
    await prefs.setString(googleAccountKey, googleId);
  }

  static const _accessTokenKey = 'access_token';
  static const _refreshTokenKey = 'refresh_token';
  static const _languageKey = 'selected_language';
  static const _roleKey = 'selected_role';
  static const _phoneNumberKey = 'phone_number';
  static const _userNameKey = 'user_name';
  static const _userLocationKey = 'user_location';
  static const _userOccupationKey = 'user_occupation';
  static const _farmNameKey = 'farm_name';
  static const _mainCropKey = 'main_crop';
  static const _userCropKey = 'user_crop';
  static const _latitudeKey = 'latitude';
  static const _longitudeKey = 'longitude';
  static const _stateKey = 'state';
  static const _districtKey = 'district';
  static const _locationConfirmedKey = 'location_confirmed_by_user';
  static const _farmPayloadKey = 'farm_payload';

  static Future<void> saveLocationConfirmed(bool confirmed) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool(_locationConfirmedKey, confirmed);
  }

  static Future<bool> isLocationConfirmed() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getBool(_locationConfirmedKey) ?? false;
  }

  static Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
  }) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_accessTokenKey, accessToken);
    await prefs.setString(_refreshTokenKey, refreshToken);
  }

  static Future<void> saveLanguage(String language) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_languageKey, language);
  }

  static Future<void> saveRole(String role) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_roleKey, role);
  }

  static Future<void> saveUserDetails({
    String? userName,
    String? userLocation,
    String? userOccupation,
    String? farmName,
    String? mainCrop,
    String? userCrop,
    String? phoneNumber,
    double? latitude,
    double? longitude,
    String? state,
    String? district,
    Map<String, dynamic>? farmPayload,
  }) async {
    final prefs = await SharedPreferences.getInstance();
    final values = <String, Object>{};
    if (userName != null) values[_userNameKey] = userName;
    if (userLocation != null) values[_userLocationKey] = userLocation;
    if (userOccupation != null) values[_userOccupationKey] = userOccupation;
    if (farmName != null) values[_farmNameKey] = farmName;
    if (mainCrop != null) values[_mainCropKey] = mainCrop;
    if (userCrop != null) values[_userCropKey] = userCrop;
    if (phoneNumber != null) values[_phoneNumberKey] = phoneNumber;
    if (latitude != null) values[_latitudeKey] = latitude;
    if (longitude != null) values[_longitudeKey] = longitude;
    if (state != null) values[_stateKey] = state;
    if (district != null) values[_districtKey] = district;
    for (final entry in values.entries) {
      if (entry.value is String) {
        await prefs.setString(entry.key, entry.value as String);
      } else if (entry.value is double) {
        await prefs.setDouble(entry.key, entry.value as double);
      }
    }
    if (farmPayload != null) {
      await prefs.setString(_farmPayloadKey, jsonEncode(farmPayload));
    }
  }

  static Future<String?> getAccessToken() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_accessTokenKey);
  }

  static Future<String?> getRefreshToken() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_refreshTokenKey);
  }

  static Future<String?>? _ongoingRefresh;
  static http.Client? clientOverride;

  static Future<String?> _performRefresh() async {
    final refreshToken = await getRefreshToken();
    if (refreshToken == null || refreshToken.isEmpty) {
      await logout();
      return null;
    }

    final client = clientOverride ?? http.Client();
    try {
      final response = await client
          .post(
            Uri.parse('${ApiConfig.baseUrl}/api/v1/auth/refresh'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({'refresh_token': refreshToken}),
          )
          .timeout(const Duration(seconds: 15));

      // A gateway failure, offline phone or malformed response cannot revoke
      // the farmer's session. Only a definitive rejection can do that.
      if (await getRefreshToken() != refreshToken) {
        throw http.ClientException('The active account changed.');
      }
      if (response.statusCode == 401 || response.statusCode == 403) {
        await logout();
        return null;
      }
      if (response.statusCode == 200) {
        final data = decodeJsonUtf8(response) as Map<String, dynamic>;
        final newAccessToken = data['access_token'] as String?;
        final newRefreshToken = data['refresh_token'] as String?;

        if (newAccessToken != null &&
            newAccessToken.isNotEmpty &&
            newRefreshToken != null &&
            newRefreshToken.isNotEmpty) {
          await saveTokens(
            accessToken: newAccessToken,
            refreshToken: newRefreshToken,
          );
          return newAccessToken;
        }
      }
    } catch (_) {
    } finally {
      if (clientOverride == null) {
        client.close();
      }
    }

    throw http.ClientException('Could not reconnect. Please try again.');
  }

  static Future<StoredSession> loadSession() async {
    final prefs = await SharedPreferences.getInstance();
    var accessToken = prefs.getString(_accessTokenKey);
    final refreshToken = prefs.getString(_refreshTokenKey);
    if (accessToken != null && !isTokenValid(accessToken)) {
      if (refreshToken != null && isTokenValid(refreshToken)) {
        try {
          accessToken = await refreshTokens();
        } on http.ClientException {
          // Keep the saved session for the next attempt. Never authorize an expired token.
          accessToken = null;
        }
      } else {
        await prefs.remove(_accessTokenKey);
        await prefs.remove(_refreshTokenKey);
        accessToken = null;
      }
    }
    final farmPayload = savedFarmPayload(prefs);
    return StoredSession(
      accessToken: accessToken,
      refreshToken: refreshToken,
      language: prefs.getString(_languageKey) ?? 'English',
      role: prefs.getString(_roleKey) ?? '',
      phoneNumber: prefs.getString(_phoneNumberKey) ?? '',
      userName: prefs.getString(_userNameKey) ?? '',
      userLocation: prefs.getString(_userLocationKey) ?? '',
      userOccupation: prefs.getString(_userOccupationKey) ?? '',
      farmName: prefs.getString(_farmNameKey) ?? '',
      mainCrop: prefs.getString(_mainCropKey) ?? '',
      userCrop: prefs.getString(_userCropKey) ?? '',
      latitude: prefs.getDouble(_latitudeKey) ?? 0.0,
      longitude: prefs.getDouble(_longitudeKey) ?? 0.0,
      state: prefs.getString(_stateKey) ?? '',
      district: prefs.getString(_districtKey) ?? '',
      locationConfirmedByUser: prefs.getBool(_locationConfirmedKey) ?? false,
      farmPayload: farmPayload,
    );
  }

  static Map<String, dynamic> savedFarmPayload(SharedPreferences prefs) {
    final payloadText = prefs.getString(_farmPayloadKey);
    Map<String, dynamic> farmPayload = {};
    if (payloadText != null) {
      try {
        farmPayload = Map<String, dynamic>.from(jsonDecode(payloadText));
      } catch (_) {
        farmPayload = {};
      }
    }
    return farmPayload;
  }

  static bool isTokenValid(String token) {
    final parts = token.split('.');
    if (parts.length != 3) return false;
    try {
      final payload = jsonDecode(
        utf8.decode(base64Url.decode(base64Url.normalize(parts[1]))),
      ) as Map<String, dynamic>;
      final expiry = payload['exp'];
      if (expiry is! num) return false;
      return DateTime.now().millisecondsSinceEpoch ~/ 1000 < expiry;
    } catch (_) {
      return false;
    }
  }

  static Future<String?> refreshTokens() async {
    if (_ongoingRefresh != null) {
      return _ongoingRefresh;
    }
    _ongoingRefresh = _performRefresh();
    try {
      return await _ongoingRefresh;
    } finally {
      _ongoingRefresh = null;
    }
  }

  static Future<void> logout() async {
    final prefs = await SharedPreferences.getInstance();
    AppState.activeFarm = const LocationState();
    await prefs.clear();
  }
}
