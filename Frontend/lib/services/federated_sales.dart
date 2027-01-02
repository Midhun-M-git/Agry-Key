import 'dart:math';
import 'package:uuid/uuid.dart';

import '../utils/federated_model.dart';
import '../utils/extra_income.dart';
import 'api_service.dart';
import 'farm_store.dart';

enum SyncResult { offline, ready, submitted, waiting, disabled }

class FederatedSales {
  final FarmStore store;
  final int profile;
  final String state, district;
  FederatedSales(this.store, this.profile, this.state, this.district);

  static const endpoint = '/api/v1/learning/federated';
  static final _busy = <String>{};
  String get _key => 'fed_sales_v1_$profile';
  String? get _session {
    final s = store.read(_key);
    return s?['state'] == state &&
            s?['district'] == district &&
            s?['session'] is String
        ? s!['session']
        : null;
  }

  bool get enabled => _session != null;
  String _data(String session) => '${_key}_$session';
  Future<bool> _mine() async => (await FarmStore.open())?.owner == store.owner;

  Future<bool> consent(bool yes) async {
    if (!await _mine()) return false;
    final old = store.read(_key)?['session'];
    if (yes && enabled) return true;
    if (old is String) {
      if (!await store.prefs.remove(store.key(_key))) return false;
      await store.prefs.remove(store.key(_data(old)));
      await store.prefs.remove(store.key('${_data(old)}_round'));
    }
    return !yes ||
        await store.save(_key, {
          'session': const Uuid().v4(),
          'state': state,
          'district': district
        });
  }

  String _date(DateTime day) => day.toIso8601String().substring(0, 10);

  ExtraResult? today(int plot, String product, DateTime now) {
    final session = _session;
    if (session == null) return null;
    final records = store.read(_data(session))?[product];
    if (records is! Map) return null;
    final entry = records['${plot}_${_date(saleDay(now))}'];
    return entry is Map
        ? ExtraResult.values.where((e) => e.name == entry['result']).firstOrNull
        : null;
  }

  // Keep only post-consent examples. One stable randomized label per
  // plot/product/India day prevents fresh noise on retries and later rounds.
  Future<bool> record(
      int plot, String product, ExtraResult? result, DateTime now) async {
    final session = _session;
    if (session == null ||
        !saleProducts.contains(product) ||
        plot <= 0 ||
        !await _mine() ||
        _session != session) {
      return false;
    }
    final key = _data(session);
    final all = store.read(key) ?? <String, dynamic>{};
    final rows = Map<String, dynamic>.from(all[product] ?? {});
    final day = saleDay(now);
    final date = _date(day), id = '${plot}_$date';
    final old = rows.remove(id);
    if (result != null) {
      final flip = old is Map && old['flip'] is bool
          ? old['flip'] as bool
          : Random.secure().nextInt(5) == 0;
      rows[id] = {
        'day': date,
        'result': result.name,
        'flip': flip,
        'label': (result == ExtraResult.gain) != flip
      };
    }
    final cutoff = _date(day.subtract(const Duration(days: 365)));
    rows.removeWhere((_, v) =>
        v is! Map ||
        v['day'] is! String ||
        (v['day'] as String).compareTo(cutoff) < 0);
    while (rows.length > 64) {
      rows.remove(rows.keys.first);
    }
    all[product] = rows;
    return store.save(key, all);
  }

  SaleRound? cached(DateTime now) {
    final s = _session;
    if (s == null) return null;
    try {
      final raw = store.read('${_data(s)}_round');
      return raw == null
          ? null
          : SaleRound.parse(raw, profile, state, district, saleDay(now));
    } catch (_) {
      return null;
    }
  }

  Future<SyncResult> sync(DateTime now, {bool force = false}) async {
    final session = _session;
    if (session == null) return SyncResult.disabled;
    final lock = store.key(_key);
    if (!_busy.add(lock)) return SyncResult.waiting;
    final day = saleDay(now);
    final key = _data(session);
    final cache = '${key}_round';
    Future<bool> current() async => await _mine() && session == _session;
    try {
      if (!await current()) return SyncResult.disabled;
      final previous = cached(now);
      final stamp = store.read(cache)?['checked'];
      if (!force &&
          previous?.day == day &&
          stamp is int &&
          now.millisecondsSinceEpoch >= stamp &&
          now.millisecondsSinceEpoch - stamp < 21600000) {
        return SyncResult.waiting;
      }
      for (var attempt = 0; attempt < 2; attempt++) {
        if (!await current()) return SyncResult.disabled;
        var raw = await ApiService.requestJson(
            method: 'GET',
            endpoint: endpoint,
            timeout: const Duration(seconds: 12));
        SaleRound parse(Map data) {
          final round = SaleRound.parse(data, profile, state, district, day);
          if (round.day != day ||
              (previous != null &&
                  (previous.pool != round.pool ||
                      saleProducts.any((p) =>
                          round.models[p]!.version <
                          previous.models[p]!.version)))) {
            throw const FormatException('Unexpected training round');
          }
          return round;
        }

        final round = parse(raw);
        if (!await current()) return SyncResult.disabled;
        final data = store.read(key);
        final updates = <String, dynamic>{};
        for (final product in saleProducts) {
          final model = round.models[product]!;
          final records = data?[product];
          if (!model.open || model.submitted || records is! Map) continue;
          final delta = trainSaleModel(model.weights, records, day);
          if (delta != null) {
            updates[product] = {'version': model.version, 'delta': delta};
          }
        }
        if (updates.isNotEmpty) {
          if (!await current()) return SyncResult.disabled;
          try {
            raw = await ApiService.requestJson(
                method: 'POST',
                endpoint: endpoint,
                timeout: const Duration(seconds: 12),
                body: {
                  'protocol': 'sales-v1',
                  'profile_id': profile,
                  'consent': true,
                  'pool': round.pool,
                  'updates': updates
                });
          } on ApiException catch (e) {
            if (e.statusCode == 409 && attempt == 0) continue;
            rethrow;
          }
          final ack = parse(raw);
          if (ack.pool != round.pool ||
              updates.keys.any((p) =>
                  !ack.models[p]!.submitted &&
                  ack.models[p]!.version <= round.models[p]!.version)) {
            throw const FormatException('Unconfirmed submission');
          }
        }
        if (!await current()) return SyncResult.disabled;
        if (!await store
            .save(cache, {...raw, 'checked': now.millisecondsSinceEpoch})) {
          return SyncResult.offline;
        }
        return updates.isEmpty ? SyncResult.ready : SyncResult.submitted;
      }
      return SyncResult.offline;
    } catch (_) {
      // Retain local examples and the last valid model on any failure.
      return SyncResult.offline;
    } finally {
      _busy.remove(lock);
    }
  }
}
