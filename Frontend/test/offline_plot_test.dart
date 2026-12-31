import 'dart:convert';
import 'package:agrikey/models/weather.dart';
import 'package:agrikey/utils/plot_outlook.dart';
import 'package:agrikey/models/farm.dart';
import 'package:agrikey/services/farm_location.dart';
import 'package:agrikey/services/farm_store.dart';
import 'package:agrikey/services/market_service.dart';
import 'package:agrikey/services/token_service.dart';
import 'package:agrikey/utils/plot_dialogue.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:geocoding/geocoding.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  test('recent saved rain follows the requested Indian calendar day', () {
    final now = DateTime.utc(2026, 12, 30, 19, 0);
    WeatherData weather(DateTime updated) => WeatherData(
            district: 'Palakkad',
            state: 'Kerala',
            temperature: 26,
            condition: 'Cloudy',
            humidity: 80,
            windSpeedKmH: 3,
            updatedAt: updated,
            forecast: [
              for (final d in [('2026-12-31', 81.0), ('2027-01-01', 23.0)])
                ForecastDay(
                    date: d.$1,
                    minTemp: 22,
                    maxTemp: 30,
                    condition: 'Cloudy',
                    rainfallProbability: d.$2)
            ]);
    final saved = weather(now.subtract(const Duration(minutes: 15)));
    String? rain(WeatherData data, int? day) =>
        plotRain(data, now, false, cached: true, planted: true, dayOffset: day);
    final d = PlotDialogue(
        () => (
              planted: 'Banana',
              suggested: null,
              summary: '',
              reason: null,
              price: null,
              rain: rain(saved, null)
            ),
        false,
        dayRain: (day) => rain(saved, day));
    expect(d.answer('മഴ വരുമോ'), contains('81%'));
    expect(d.answer('നാളെയോ?'), contains('23%'));
    expect(d.answer('what about today'), contains('31/12 00:15'));
    expect(d.answer('day after tomorrow'), contains('don’t have'));
    expect(d.answer('will it rain tomorrow'), isNot(contains('81%')));
    d.clear();
    expect(d.answer('tomorrow'), isNull);
    expect(rain(weather(now.subtract(const Duration(hours: 4))), 1), isNull);
    expect(rain(weather(now.add(const Duration(minutes: 1))), 0), isNull);
  });
  final now = DateTime.now().toUtc();
  final day = MarketPrice.indiaTime(now).toIso8601String().split('T').first;
  final a = Plot(
      id: 11,
      plotName: 'Home',
      latitude: 10.52,
      longitude: 76.21,
      acreage: 1,
      farmerConfirmed: true,
      cropSowed: false);
  final b = Plot(
      id: 9,
      plotName: 'Hill',
      latitude: 10.77,
      longitude: 76.65,
      acreage: 3,
      farmerConfirmed: true,
      cropSowed: true,
      currentCrop: 'Banana');
  final farm = SavedFarmProfile(farmerProfileId: 77, plots: [a, b]);
  String token(String id) =>
      'test.${base64Url.encode(utf8.encode(jsonEncode({'sub': id})))}.test';
  setUp(() =>
      SharedPreferences.setMockInitialValues({'access_token': token('one')}));
  test(
      'two plots retain separate advice with strict eligibility and account isolation',
      () async {
    final store = (await FarmStore.open())!;
    for (final plot in [a, b]) {
      await store.select(77, plot.id!);
      await store.savePlot({
        'profileId': 77,
        'id': plot.id,
        'acres': plot.planningAcres,
        'lat': plot.latitude,
        'lng': plot.longitude,
        'state': 'Kerala',
        'district': plot == a ? 'Thrissur' : 'Palakkad',
        'irrigation': true,
        'cropSowed': plot.cropSowed,
        'reported': plot.currentCrop,
        'time': now.toIso8601String(),
        'result': {'marker': plot.plotName}
      });
    }
    final reopened = (await FarmStore.open())!;
    Map? read(Plot plot, String district,
            {bool water = true, DateTime? clock, FarmStore? from}) =>
        (from ?? reopened).savedPlot(farm, plot,
            state: 'Kerala',
            district: district,
            water: water,
            now: clock ?? now);
    expect(reopened.selection(77), 9);
    expect(read(a, 'Thrissur')!['result']['marker'], 'Home');
    expect(read(b, 'Palakkad')!['result']['marker'], 'Hill');
    expect(read(b, 'Thrissur'), isNull);
    expect(read(b, 'Palakkad', water: false), isNull);
    expect(
        read(b, 'Palakkad', clock: now.add(const Duration(hours: 24))), isNull);
    expect(read(b, 'Palakkad', clock: now.subtract(const Duration(seconds: 1))),
        isNull);
    for (final change in [
      {'latitude': 10.9},
      {'acreage': 2},
      {'current_crop': 'Ginger'},
      {'soil_type': 'clay'}
    ]) {
      expect(
          read(Plot.fromJson({...b.toJson(), ...change}), 'Palakkad'), isNull);
    }
    await store.prefs.setString('access_token', token('two'));
    final other = (await FarmStore.open())!;
    expect(other.selection(77), isNull);
    expect(read(a, 'Thrissur', from: other), isNull);
    await store.prefs.setString('access_token', token('one'));
    await TokenService.saveUserDetails(farmPayload: {
      'farmer_profile_id': 77,
      'plots': [a.toJson(), b.toJson()]
    });
    await store.rememberPlanting(
        77,
        Plot.fromJson(
            {...a.toJson(), 'crop_sowed': true, 'current_crop': 'Paddy'}));
    expect(read(a, 'Thrissur'), isNull);
    expect(read(b, 'Palakkad'), isNotNull);
    final saved = SavedFarmProfile.fromJson(
        (await TokenService.loadSession()).farmPayload);
    expect(saved.plots.map((p) => p.currentCrop), ['Paddy', 'Banana']);
    await store.forgetPlots();
    expect(read(b, 'Palakkad'), isNull);
    expect(store.selection(77), isNull);
  });
  test('each mapped location survives a disconnected restart', () async {
    var calls = 0;
    for (final offline in [false, true]) {
      for (final plot in [a, b]) {
        final district = plot == a ? 'Thrissur' : 'Palakkad';
        final result = await resolveFarmProfile({
          'farmer_profile_id': 77,
          'plots': [plot.toJson()]
        }, secondary: plot == b, lookup: (lat, lng) async {
          calls++;
          if (offline) throw Exception('offline');
          return [
            Placemark(
                administrativeArea: 'Kerala', subAdministrativeArea: district)
          ];
        });
        expect(result.district, district);
      }
    }
    expect(calls, 2);
  });
  test(
      'offline speech reads dated crop searches without losing grades or calling the network',
      () async {
    Map row(String crop, int price, {String grade = 'A'}) => {
          'state': 'Kerala',
          'district': 'Palakkad',
          'crop': crop,
          'price': price,
          'grade': grade,
          'unit': 'quintal',
          'validation_status': 'VALID',
          'official_source': 'Agmarknet Live API',
          'observation_date': day,
          'mandi': 'Town',
          'is_live': true,
          'data_quality': 'LIVE'
        };
    await DistrictPriceCache.write('Kerala', 'Palakkad', [row('Paddy', 3200)]);
    for (final rows in [
      [row('Banana', 3800), row('Banana', 2700, grade: 'B')],
      [
        {
          ...row('Banana', 9999),
          'observation_date':
              MarketPrice.indiaTime(now.subtract(const Duration(days: 1)))
                  .toIso8601String()
                  .split('T')
                  .first
        },
        {...row('Paddy', 8000), 'district': 'Thrissur'}
      ],
      []
    ]) {
      await DistrictPriceCache.write('Kerala', 'Palakkad', rows, partial: true);
    }
    final prices = await DistrictPriceCache.read('Kerala', 'Palakkad', '');
    expect(prices.length, 3);
    expect(prices.every((p) => !p.isLive), isTrue);
    var requests = 0;
    final chat = PlotDialogue(
        () => (
              planted: 'Banana',
              suggested: null,
              summary: '',
              rain: null,
              price: null,
              reason: null
            ),
        false,
        quote: (crop) async {
          requests++;
          return 'network';
        },
        savedQuote: (crop) async =>
            localMarketReply(prices, crop, 'Kerala', 'Palakkad', false, now));
    final reply =
        await chat.resolve(chat.answer('price today')!, offline: true);
    expect(reply, contains(day));
    expect(reply, contains('Reference price'));
    expect(reply, contains('38 rupees'));
    expect(reply, isNot(contains('99.99')));
    expect(requests, 0);
  });
}
