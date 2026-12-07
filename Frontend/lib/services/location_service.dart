import 'package:flutter/foundation.dart';
import 'package:geocoding/geocoding.dart';
import 'package:geolocator/geolocator.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../core/app_state.dart';

class LocationResult {
  final double latitude;
  final double longitude;
  final String village;
  final String subDistrict;
  final String district;
  final String state;
  final String country;
  final String source;
  final bool isApproximate;
  final String permissionStatus;

  LocationResult({
    required this.latitude,
    required this.longitude,
    this.village = '',
    this.subDistrict = '',
    required this.district,
    required this.state,
    this.country = 'India',
    required this.source,
    this.isApproximate = false,
    this.permissionStatus = 'granted',
  });
}

class LocationService {
  /// Fetches physical GPS position with fast cache check & 5s timeout.
  static Future<Position?> getCurrentLocation() async {
    try {
      bool serviceEnabled = await Geolocator.isLocationServiceEnabled();
      if (!serviceEnabled) {
        return await Geolocator.getLastKnownPosition();
      }

      LocationPermission permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) {
        permission = await Geolocator.requestPermission();
      }

      if (permission == LocationPermission.denied ||
          permission == LocationPermission.deniedForever) {
        return await Geolocator.getLastKnownPosition();
      }

      // Check fast last known position first (instant response)
      final lastKnown = await Geolocator.getLastKnownPosition();
      if (lastKnown != null) {
        return lastKnown;
      }

      // Fetch fresh GPS position with 5-second timeout
      return await Geolocator.getCurrentPosition(
        timeLimit: const Duration(seconds: 5),
      );
    } catch (_) {
      try {
        return await Geolocator.getLastKnownPosition();
      } catch (_) {
        return null;
      }
    }
  }

  static Future<Position?> getCurrentPosition() => getCurrentLocation();

  static const String _prefFarmLat = 'agrykey_farm_lat';
  static const String _prefFarmLon = 'agrykey_farm_lon';
  static const String _prefFarmDistrict = 'agrykey_farm_district';
  static const String _prefFarmState = 'agrykey_farm_state';
  static const String _prefFarmSubDistrict = 'agrykey_farm_sub_district';
  static const String _prefFarmVillage = 'agrykey_farm_village';
  static const String _prefFarmCountry = 'agrykey_farm_country';
  static const String _prefFarmSource = 'agrykey_farm_source';

  /// Persists the farmer's confirmed farm location separately from current device GPS.
  static Future<void> saveConfirmedFarmLocation(LocationResult farmLoc) async {
    AppState.farmLatitude = farmLoc.latitude;
    AppState.farmLongitude = farmLoc.longitude;
    AppState.farmDistrict = farmLoc.district;
    AppState.farmState = farmLoc.state;
    AppState.farmSubDistrict = farmLoc.subDistrict;
    AppState.farmVillage = farmLoc.village;
    AppState.farmCountry = farmLoc.country;
    AppState.farmLocationSource = farmLoc.source;
    AppState.farmLocationConfirmed = true;
    _syncAppState(farmLoc.latitude, farmLoc.longitude, farmLoc.district, farmLoc.state);

    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setDouble(_prefFarmLat, farmLoc.latitude);
      await prefs.setDouble(_prefFarmLon, farmLoc.longitude);
      await prefs.setString(_prefFarmDistrict, farmLoc.district);
      await prefs.setString(_prefFarmState, farmLoc.state);
      await prefs.setString(_prefFarmSubDistrict, farmLoc.subDistrict);
      await prefs.setString(_prefFarmVillage, farmLoc.village);
      await prefs.setString(_prefFarmCountry, farmLoc.country);
      await prefs.setString(_prefFarmSource, farmLoc.source);
    } catch (_) {}
  }

  /// Loads the last confirmed farm location from local cache if available.
  static Future<LocationResult?> loadCachedFarmLocation() async {
    if (AppState.farmLocationConfirmed && AppState.farmDistrict.isNotEmpty) {
      return LocationResult(
        latitude: AppState.farmLatitude,
        longitude: AppState.farmLongitude,
        village: AppState.farmVillage,
        subDistrict: AppState.farmSubDistrict,
        district: AppState.farmDistrict,
        state: AppState.farmState,
        country: AppState.farmCountry,
        source: 'SAVED_FARM_CACHE',
      );
    }
    try {
      final prefs = await SharedPreferences.getInstance();
      final dist = prefs.getString(_prefFarmDistrict) ?? '';
      final st = prefs.getString(_prefFarmState) ?? '';
      final lat = prefs.getDouble(_prefFarmLat) ?? 0.0;
      final lon = prefs.getDouble(_prefFarmLon) ?? 0.0;
      if (dist.isNotEmpty && st.isNotEmpty && (lat != 0.0 || lon != 0.0)) {
        final res = LocationResult(
          latitude: lat,
          longitude: lon,
          village: prefs.getString(_prefFarmVillage) ?? '',
          subDistrict: prefs.getString(_prefFarmSubDistrict) ?? '',
          district: dist,
          state: st,
          country: prefs.getString(_prefFarmCountry) ?? 'India',
          source: 'SAVED_FARM_CACHE',
        );
        AppState.farmLatitude = lat;
        AppState.farmLongitude = lon;
        AppState.farmDistrict = dist;
        AppState.farmState = st;
        AppState.farmSubDistrict = res.subDistrict;
        AppState.farmVillage = res.village;
        AppState.farmCountry = res.country;
        AppState.farmLocationSource = 'SAVED_FARM_CACHE';
        AppState.farmLocationConfirmed = true;
        return res;
      }
    } catch (_) {}
    return null;
  }

  /// Resolves device GPS location (with explicit permission handling, never IP geolocation).
  /// Falls back to saved farm cache only if GPS is unavailable or permission is denied.
  static Future<LocationResult?> resolveRealLocation({bool requestPermissionIfNeeded = true}) async {
    try {
      final serviceEnabled = await Geolocator.isLocationServiceEnabled();
      if (!serviceEnabled) {
        return await loadCachedFarmLocation();
      }

      var permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied && requestPermissionIfNeeded) {
        permission = await Geolocator.requestPermission();
      }
      if (permission == LocationPermission.denied ||
          permission == LocationPermission.deniedForever) {
        return await loadCachedFarmLocation();
      }

      final accuracy = await Geolocator.getLocationAccuracy();
      final isApprox = accuracy == LocationAccuracyStatus.reduced;
      final pos = await getCurrentLocation();
      if (pos != null) {
        String village = '';
        String subDist = '';
        String dist = '';
        String st = '';
        String country = 'India';
        try {
          final placemarks = await placemarkFromCoordinates(pos.latitude, pos.longitude);
          if (placemarks.isNotEmpty) {
            final p = placemarks.first;
            village = p.locality?.isNotEmpty == true ? p.locality! : (p.subLocality ?? '');
            subDist = p.subLocality ?? '';
            dist = p.subAdministrativeArea?.isNotEmpty == true
                ? p.subAdministrativeArea!
                : (p.locality?.isNotEmpty == true ? p.locality! : '');
            st = p.administrativeArea?.isNotEmpty == true ? p.administrativeArea! : '';
            if (p.country?.isNotEmpty == true) country = p.country!;
          }
        } catch (_) {}

        AppState.deviceLatitude = pos.latitude;
        AppState.deviceLongitude = pos.longitude;
        AppState.deviceVillage = village;
        AppState.deviceDistrict = dist;
        AppState.deviceState = st;
        AppState.deviceCountry = country;
        AppState.deviceLocationSource = isApprox ? 'GPS_APPROXIMATE' : 'GPS_PRECISE';

        if (dist.isNotEmpty && st.isNotEmpty) {
          if (!AppState.farmLocationConfirmed) {
            _syncAppState(pos.latitude, pos.longitude, dist, st);
          }
          return LocationResult(
            latitude: pos.latitude,
            longitude: pos.longitude,
            village: village,
            subDistrict: subDist,
            district: dist,
            state: st,
            country: country,
            source: AppState.deviceLocationSource,
            isApproximate: isApprox,
            permissionStatus: 'granted',
          );
        }
      }
    } catch (e) {
      debugPrint('[LocationService] GPS resolution error: $e');
    }

    final cachedFarm = await loadCachedFarmLocation();
    if (cachedFarm != null) {
      return cachedFarm;
    }

    if (AppState.district.isNotEmpty && AppState.state.isNotEmpty && AppState.latitude != 0.0) {
      return LocationResult(
        latitude: AppState.latitude,
        longitude: AppState.longitude,
        district: AppState.district,
        state: AppState.state,
        source: 'OFFLINE_CACHE',
      );
    }

    // Fail closed: Never fabricate default locations or use IP geolocation
    return null;
  }

  static void _syncAppState(double lat, double lon, String dist, String st) {
    AppState.latitude = lat;
    AppState.longitude = lon;
    AppState.userLatitude = lat;
    AppState.userLongitude = lon;
    AppState.district = dist;
    AppState.state = st;
    AppState.userDistrict = dist;
    AppState.userState = st;
    if (AppState.userLocation.isEmpty) {
      AppState.userLocation = '$dist, $st';
    }
  }
}