import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:agrikey/services/ai_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:agrikey/core/app_state.dart';
import 'package:agrikey/models/farm.dart';
import 'package:agrikey/services/weather_service.dart';
import 'package:agrikey/services/farm_location.dart';
import 'package:geocoding/geocoding.dart';
import 'package:agrikey/services/location_service.dart';

void main() {
  test('Voice and fallback chat send the same farm district', () async {
    AppState.useFarm(const SavedFarmProfile(
      farmerProfileId: 3,
      district: 'Thrissur',
      state: 'Kerala',
      latitude: 10.5,
      longitude: 76.2,
    ));
    AppState.deviceDistrict = 'Palakkad';
    final requests = <http.Request>[];
    await http.runWithClient(
      () =>
          AIService.askFarmVoiceQuery(question: 'Farm prices?', language: 'ml'),
      () => MockClient((request) async {
        requests.add(request);
        return http.Response('{}', 503);
      }),
    );
    expect(
        requests.map((r) => r.url.pathSegments.last), ['voice-query', 'chat']);
    for (final request in requests) {
      final body = jsonDecode(request.body);
      expect(body['district'], 'Thrissur');
      expect(body['state'], 'Kerala');
    }
    expect(jsonDecode(requests.first.body)['latitude'], 10.5);
    expect(jsonDecode(requests.first.body)['longitude'], 76.2);
  });

  test('Confirmed plot overrides stale profile and is cached by coordinates',
      () async {
    SharedPreferences.setMockInitialValues({});
    final plot = Plot(
            plotName: 'Farm',
            latitude: 10.5,
            longitude: 76.2,
            farmerConfirmed: true)
        .toJson();
    final json = {
      'farmer_profile_id': 1,
      'district': 'Palakkad',
      'state': 'Kerala',
      'plots': [plot],
    };
    var calls = 0;
    Future<List<Placemark>> lookup(double lat, double lng) async {
      calls++;
      return [
        Placemark(
            administrativeArea: 'Keralam',
            locality: lat == 10.5 ? 'Thrissur' : 'Palakkad')
      ];
    }

    for (var i = 0; i < 2; i++) {
      AppState.useFarm(await resolveFarmProfile(json, lookup: lookup));
      expect(AppState.activeFarm.state, 'Kerala');
      expect(AppState.advisoryLocation.district, 'Thrissur');
    }
    expect(calls, 1);
    expect(json['district'], 'Palakkad');
    plot['latitude'] = 10.8;
    expect(
        (await resolveFarmProfile(json, lookup: lookup)).district, 'Palakkad');
    expect(calls, 2);
  });

  test('Farm advice follows the latest confirmed plot when the phone moves',
      () {
    final profile = SavedFarmProfile(
      farmerProfileId: 1,
      district: 'Palakkad',
      state: 'Kerala',
      latitude: 10.7,
      longitude: 76.6,
      plots: [
        for (final day in [1, 3, 2])
          Plot(
              id: day,
              plotName: 'Plot $day',
              farmerConfirmed: day != 3,
              measuredAt: DateTime(2026, 1, day),
              latitude: 10.75 + day / 100,
              longitude: 76.65),
      ],
    );
    AppState.useFarm(profile);
    AppState.deviceDistrict = 'Thrissur';
    expect(profile.primaryPlot?.id, 2);
    expect(AppState.advisoryLocation.district, 'Palakkad');
    expect(AppState.activeFarm.latitude, closeTo(10.77, 0.0001));
    expect(AppState.activeFarm.longitude, 76.65);
  });

  test('equal plot dates keep the same measured area across refreshes', () {
    for (final ids in [
      [1, 2],
      [2, 1]
    ]) {
      final farm = SavedFarmProfile(farmerProfileId: 1, plots: [
        for (final id in ids)
          Plot(
              id: id,
              plotName: 'Plot $id',
              farmerConfirmed: true,
              latitude: 10.7,
              longitude: 76.6,
              acreage: 9,
              areaSqM: 4046.8564224 * id)
      ]);
      expect(farm.primaryPlot?.id, 2);
      expect(farm.primaryPlot?.planningAcres, closeTo(2, 0.0001));
    }
  });

  test('Incomplete plot falls back to both farm coordinates', () {
    AppState.useFarm(SavedFarmProfile(
        farmerProfileId: 2,
        district: 'Thrissur',
        state: 'Kerala',
        latitude: 10.5,
        longitude: 76.2,
        plots: [
          Plot(plotName: 'Partial', latitude: 10.8, farmerConfirmed: true)
        ]));
    expect(AppState.activeFarm.latitude, 10.5);
    expect(AppState.activeFarm.longitude, 76.2);
    expect(AppState.advisoryLocation.district, 'Thrissur');
  });

  test('Missing farm does not use phone GPS or a default district', () async {
    AppState.useFarm(const SavedFarmProfile(farmerProfileId: 3));
    AppState.deviceLatitude = 10.5;
    AppState.deviceLongitude = 76.2;
    expect(AppState.advisoryLocation.district, isEmpty);
    expect(await WeatherService.fetchWeather(), isNull);
  });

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
