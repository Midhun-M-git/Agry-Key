import 'dart:convert';
import 'package:geocoding/geocoding.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../models/farm.dart';
import 'api_service.dart';

const keralaDistricts = {
  'Palakkad',
  'Thrissur',
  'Ernakulam',
  'Malappuram',
  'Kozhikode',
  'Wayanad',
  'Kannur',
  'Kasaragod',
  'Idukki',
  'Kottayam',
  'Alappuzha',
  'Pathanamthitta',
  'Kollam',
  'Thiruvananthapuram',
};

/// Resolve the confirmed boundary centre, never the phone's position.
/// Cache only the most recent address, keyed by profile and both coordinates.
Future<SavedFarmProfile> resolveFarmProfile(
  Map<String, dynamic> json, {
  bool secondary = false,
  Future<List<Placemark>> Function(double, double) lookup =
      placemarkFromCoordinates,
}) async {
  final profile = SavedFarmProfile.fromJson(json);
  final plot = profile.primaryPlot;
  if (plot == null) return profile;
  final lat = plot.latitude!;
  final lng = plot.longitude!;
  final key = secondary
      ? 'plot_address_v1_${profile.farmerProfileId}_${plot.id}'
      : 'plot_address_v1_${profile.farmerProfileId}';
  Map<String, dynamic>? address;
  SharedPreferences? prefs;
  try {
    prefs = await SharedPreferences.getInstance();
    final cached = jsonDecode(prefs.getString(key) ?? 'null');
    if (cached is Map<String, dynamic> &&
        cached['latitude'] == lat &&
        cached['longitude'] == lng) {
      address = cached;
    }
  } catch (_) {
    // A damaged or unavailable cache should not prevent a fresh lookup.
  }
  if (address == null) {
    try {
      final places = await lookup(lat, lng).timeout(const Duration(seconds: 4));
      for (final place in [
        ...places
            .where((p) => p.subAdministrativeArea?.trim().isNotEmpty == true),
        ...places
            .where((p) => p.subAdministrativeArea?.trim().isNotEmpty != true),
      ]) {
        var district = place.subAdministrativeArea?.trim() ?? '';
        var state = place.administrativeArea?.trim() ?? '';
        if (state == 'Keralam') state = 'Kerala';
        if (district.isEmpty && state == 'Kerala') {
          final locality = place.locality?.trim().toLowerCase();
          district = keralaDistricts
                  .where((d) => d.toLowerCase() == locality)
                  .firstOrNull ??
              '';
        }
        if (district.isEmpty || state.isEmpty) continue;
        address = {
          'latitude': lat,
          'longitude': lng,
          'district': district,
          'state': state,
          'village': place.locality,
          'sub_district': null,
        };
        break;
      }
    } catch (_) {}
    if (address == null) {
      try {
        final region =
            await ApiService.reverseGeocode(latitude: lat, longitude: lng)
                .timeout(const Duration(seconds: 4));
        if (region['is_fallback'] != true &&
            region['success'] != false &&
            (region['district'] as String?)?.trim().isNotEmpty == true &&
            (region['state'] as String?)?.trim().isNotEmpty == true) {
          address = {
            'latitude': lat,
            'longitude': lng,
            'district': region['district'],
            'state': region['state'],
            'village': region['locality']
          };
        }
      } catch (_) {
        // Weather can still use the boundary. Never guess a plot's district.
      }
    }
    if (address != null) {
      try {
        await prefs?.setString(key, jsonEncode(address));
      } catch (_) {}
    }
  }
  return SavedFarmProfile.fromJson({
    ...json,
    'latitude': lat,
    'longitude': lng,
    'district': null,
    'state': null,
    'sub_district': null,
    'village': null,
    ...?address,
  });
}
