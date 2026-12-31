import 'dart:convert';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:uuid/uuid.dart';
import '../models/farm.dart';
import 'api_service.dart';
import 'token_service.dart';
import 'edge_knowledge_service.dart';

class FarmStore {
  final String owner;
  final SharedPreferences prefs;
  FarmStore._(this.owner, this.prefs);

  static Future<FarmStore?> open() async {
    final token = await TokenService.getAccessToken();
    if (token == null) return null;
    try {
      final payload = jsonDecode(utf8
          .decode(base64Url.decode(base64Url.normalize(token.split('.')[1]))));
      final id = payload['sub']?.toString();
      if (id == null || id.isEmpty) return null;
      return FarmStore._(id, await SharedPreferences.getInstance());
    } catch (_) {
      return null;
    }
  }

  String key(String name) => 'farm_v2_${owner}_$name';
  Map<String, dynamic>? read(String name) {
    try {
      return jsonDecode(prefs.getString(key(name)) ?? 'null')
          as Map<String, dynamic>?;
    } catch (_) {
      return null;
    }
  }

  Future<bool> save(String name, Map data) =>
      prefs.setString(key(name), jsonEncode(data));
  // Keep the selected plot separate from its last successful response.
  // An offline switch must never destroy another plot's saved advice.
  int? selection(int profileId) =>
      prefs.getInt(key('selected_plot_$profileId'));

  Future<bool> select(int profileId, int id) =>
      prefs.setInt(key('selected_plot_$profileId'), id);

  Future<bool> savePlot(Map<String, dynamic> data) =>
      save('home_${data['profileId']}_${data['id']}', data);

  Map<String, dynamic>? savedPlot(
    SavedFarmProfile profile,
    Plot plot, {
    required String state,
    required String district,
    required bool? water,
    required DateTime now,
  }) {
    final id = plot.id;
    if (id == null ||
        !plot.farmerConfirmed ||
        district.isEmpty ||
        state.isEmpty ||
        !SavedFarmProfile.validCoordinates(plot.latitude, plot.longitude) ||
        (plot.planningAcres ?? 0) <= 0) {
      return null;
    }
    final data = read('home_${profile.farmerProfileId}_$id') ??
        (profile.primaryPlot?.id == id ? read('home') : null);
    if (data == null ||
        data['id'] != id ||
        data['profileId'] != profile.farmerProfileId ||
        data['lat'] != plot.latitude ||
        data['lng'] != plot.longitude ||
        data['acres'] != plot.planningAcres ||
        data['plot_soil'] != plot.soilType ||
        data['irrigation'] != water ||
        data['district'] != district ||
        data['state'] != state ||
        data['cropSowed'] != plot.cropSowed ||
        data['reported'] !=
            (plot.currentCrop ?? plot.cropsCurrentlyGrown.firstOrNull) ||
        data['result'] is! Map<String, dynamic>) {
      return null;
    }
    final at = DateTime.tryParse(data['time']?.toString() ?? '');
    if (at == null ||
        at.isAfter(now) ||
        now.difference(at) >= const Duration(hours: 24)) {
      return null;
    }
    return data;
  }

  Future<void> rememberPlanting(int profileId, Plot saved) async {
    final id = saved.id;
    if (id == null) return;
    try {
      await prefs.remove(key('home_${profileId}_$id'));
      if (read('home')?['id'] == id) await prefs.remove(key('home'));
      final payload = TokenService.savedFarmPayload(prefs);
      final plots = payload['plots'];
      if (payload['farmer_profile_id'] != profileId ||
          plots is! List ||
          (await open())?.owner != owner) {
        return;
      }
      await TokenService.saveUserDetails(farmPayload: {
        ...payload,
        'plots': [
          for (final plot in plots)
            if (plot is Map && plot['id'] == id)
              {
                ...plot,
                'current_crop': saved.currentCrop,
                'crop_sowed': saved.cropSowed,
                'crops_currently_grown': saved.cropsCurrentlyGrown,
                'sowed_at': saved.sowedAt?.toIso8601String()
              }
            else
              plot,
        ],
      });
    } catch (_) {
      // A local storage error must not report a failed server update.
    }
  }

  Future<void> forgetPlots() async {
    for (final k in prefs
        .getKeys()
        .where((k) =>
            k == key('home') ||
            k.startsWith(key('home_')) ||
            k.startsWith(key('selected_plot_')))
        .toList()) {
      await prefs.remove(k);
    }
  }

  static final _busy = <String>{};
  Iterable<String> get pending =>
      prefs.getKeys().where((k) => k.startsWith(key('pending_')));

  Future<bool> submit(int plotId, String cropId, String date, double kg) async {
    final id = const Uuid().v4();
    final data = {
      'observationId': id,
      'plotId': plotId,
      'cropId': cropId,
      'harvestDate': date,
      'yieldKg': kg,
      'confirmed': true
    };
    if (!await save('pending_$id', data)) {
      throw StateError('Cannot save harvest');
    }
    if (await EdgeKnowledgeService.canSync()) await flush(first: id);
    return !prefs.containsKey(key('pending_$id'));
  }

  Future<void> flush(
      {String? first, void Function(int plotId)? onAccepted}) async {
    if (!_busy.add(owner)) return;
    try {
      final keys = pending.toList();
      for (final k in keys) {
        if ((await open())?.owner != owner ||
            !await EdgeKnowledgeService.canSync()) {
          return;
        }
        final row = jsonDecode(prefs.getString(k)!);
        final single = first == row['observationId'];
        try {
          final result = await ApiService.requestJson(
              method: 'POST',
              endpoint: single
                  ? '/api/v1/learning/record-outcome'
                  : '/api/v1/learning/sync-outcomes',
              body: single
                  ? row
                  : {
                      'outcomes': [row]
                    },
              timeout: const Duration(seconds: 7));
          if ([
            ...?result['accepted'] as List?,
            ...?result['duplicates'] as List?
          ].contains(row['observationId'])) {
            if (await prefs.remove(k) && row['plotId'] is int) {
              onAccepted?.call(row['plotId']);
            }
          }
        } on ApiException catch (error) {
          if ([404, 409, 422].contains(error.statusCode)) {
            if (!await save('review_${row["observationId"]}', row)) return;
            await prefs.remove(k);
            if (single) rethrow;
            continue;
          }
          break;
        }
      }
    } finally {
      _busy.remove(owner);
    }
  }
}
