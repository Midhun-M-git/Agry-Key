import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:agrikey/core/app_state.dart';
import 'package:agrikey/services/location_service.dart';

void main() {
  test('Saved farm location stays separate from current device GPS', () async {
    SharedPreferences.setMockInitialValues({});
    AppState.deviceLatitude = 9.9816;
    AppState.deviceLongitude = 76.2999;
    AppState.deviceDistrict = 'Ernakulam';
    AppState.deviceState = 'Kerala';

    final farmLoc = LocationResult(
      latitude: 10.7867,
      longitude: 76.6547,
      village: 'Vadakkanchery',
      subDistrict: 'Alathur',
      district: 'Palakkad',
      state: 'Kerala',
      country: 'India',
      source: 'SAVED_FARM_MANUAL',
    );
    await LocationService.saveConfirmedFarmLocation(farmLoc);

    expect(AppState.farmDistrict, 'Palakkad');
    expect(AppState.deviceDistrict, 'Ernakulam');
    expect(AppState.farmLocationConfirmed, isTrue);

    AppState.farmLocationConfirmed = false;
    AppState.farmDistrict = '';
    final loaded = await LocationService.loadCachedFarmLocation();
    expect(loaded, isNotNull);
    expect(loaded!.district, 'Palakkad');
    expect(loaded.village, 'Vadakkanchery');
    expect(loaded.source, 'SAVED_FARM_CACHE');
  });
}
