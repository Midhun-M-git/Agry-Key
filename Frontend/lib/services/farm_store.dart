import 'dart:convert';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:uuid/uuid.dart';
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
