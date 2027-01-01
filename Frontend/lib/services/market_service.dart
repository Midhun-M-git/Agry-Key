import 'dart:async';
import 'dart:convert';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:http/http.dart' as http;

import '../core/api_config.dart';
import '../utils/http_json.dart';

class MarketPrice {
  final String crop;
  final String? variety;
  final String? grade;
  final double price;
  final String unit;
  final double? changePercent;
  final String? mandi;
  final String? source;
  final String? observationDate;
  final bool _verifiedLive;
  final bool validated;
  final String? state, district;

  static DateTime indiaTime(DateTime instant) =>
      instant.toUtc().add(const Duration(hours: 5, minutes: 30));

  bool isLiveAt(DateTime instant) =>
      _verifiedLive &&
      observationDate == indiaTime(instant).toIso8601String().split('T').first;

  bool get isLive => isLiveAt(DateTime.now());

  // Use the same paise precision in speech and on the price card. Never
  // convert a crate, bunch or other unit of unknown weight into kilograms.
  String? get kilogramPrice {
    final weight = switch (unit.trim().toLowerCase()) {
      'kg' => 1,
      'quintal' => 100,
      'tonne' => 1000,
      _ => null,
    };
    if (weight == null || !price.isFinite || price <= 0) return null;
    return _amount(price / weight);
  }

  static String _amount(double value) =>
      value.toStringAsFixed(2).replaceFirst(RegExp(r'\.00$'), '');

  String get priceLabel {
    final kilo = kilogramPrice;
    final amount = _amount(price).replaceAllMapped(
        RegExp(r'(\d)(?=(\d{2})+\d(?:\.|$))'), (m) => '${m[1]},');
    return '₹$amount / $unit'
        '${kilo != null && unit.trim().toLowerCase() != 'kg' ? ' (₹$kilo/kg)' : ''}';
  }

  String spokenPrice({required bool ml}) {
    final kilo = kilogramPrice;
    final amount = kilo ?? _amount(price);
    final basis = kilo != null ? (ml ? 'കിലോ' : 'kilogram') : unit;
    return [
      if (!isLive) ml ? 'പഴയ വില' : 'Reference price',
      description(ml: ml),
      if (mandi?.trim().isNotEmpty == true) mandi!,
      if (observationDate != null) observationDate!,
      ml ? 'ഒരു $basisയ്ക്ക് $amount രൂപ' : '$amount rupees per $basis',
      ml
          ? 'വിൽക്കും മുമ്പ് ഇന്നത്തെ വില ചോദിച്ച് ഉറപ്പാക്കുക'
          : 'Confirm today’s price with the buyer before selling',
    ].join('. ');
  }

  const MarketPrice({
    required this.crop,
    this.variety,
    this.grade,
    required this.price,
    required this.unit,
    this.changePercent,
    this.mandi,
    this.source,
    this.observationDate,
    this.validated = false,
    this.state,
    this.district,
    bool isLive = false,
  }) : _verifiedLive = isLive;

  bool get isUp => (changePercent ?? 0) >= 0;

  String description({required bool ml}) {
    final cleanCrop = crop.trim();
    final cleanVariety = variety?.trim() ?? '';
    final cleanGrade = grade?.trim() ?? '';
    final parts = <String>[cleanCrop];
    if (cleanVariety.isNotEmpty &&
        cleanVariety.toLowerCase() != cleanCrop.toLowerCase() &&
        cleanVariety.toLowerCase() != 'other') {
      parts.add(cleanVariety);
    }
    if (cleanGrade.isNotEmpty) {
      final normalizedGrade = cleanGrade
          .replaceFirst(RegExp(r'^grade\s+', caseSensitive: false), '')
          .trim();
      if (normalizedGrade.toUpperCase() == 'FAQ') {
        parts.add(ml ? 'സാധാരണ ഗുണമേന്മ' : 'Standard');
      } else {
        parts.add(ml ? 'ഗ്രേഡ് $normalizedGrade' : 'Grade $normalizedGrade');
      }
    }
    return parts.join(' · ');
  }

  factory MarketPrice.fromJson(Map<String, dynamic> json) {
    final rawPrice = json['price'] ??
        json['modal_price'] ??
        json['price_per_quintal'] ??
        json['price_per_unit'];
    final price = double.tryParse('$rawPrice');
    final unit = (json['unit'] ?? json['price_unit'])?.toString().trim();
    if (price == null ||
        !price.isFinite ||
        price <= 0 ||
        unit == null ||
        unit.isEmpty) {
      throw const FormatException('Incomplete price record');
    }
    final rawChange =
        json['change_percent'] ?? json['change'] ?? json['trend_percent'];
    final today = DateTime.now()
        .toUtc()
        .add(const Duration(hours: 5, minutes: 30))
        .toIso8601String()
        .split('T')
        .first;
    final source =
        (json['official_source'] ?? json['source'])?.toString().trim();
    final observation = json['observation_date']?.toString().trim();
    final parsed = observation == null ? null : DateTime.tryParse(observation);
    if (json['validation_status'] == 'REJECTED' ||
        parsed == null ||
        parsed.toIso8601String().split('T').first != observation ||
        observation!.compareTo(today) > 0) {
      throw const FormatException('Invalid market observation');
    }
    return MarketPrice(
      variety: json['variety']?.toString().trim(),
      grade: json['grade']?.toString().trim(),
      crop:
          '${json['crop'] ?? json['commodity'] ?? json['name'] ?? 'Unknown crop'}',
      price: price,
      unit: unit,
      changePercent: rawChange is num
          ? rawChange.toDouble()
          : double.tryParse('${rawChange ?? ''}'),
      mandi: json['mandi']?.toString() ?? json['mandi_name']?.toString(),
      source: source,
      validated: json['validation_status'] == 'VALID',
      state: json['state']?.toString().trim(),
      district: json['district']?.toString().trim(),
      observationDate: observation,
      isLive: json['is_live'] == true &&
          json['is_fresh'] != false &&
          json['data_quality'] == 'LIVE' &&
          json['validation_status'] == 'VALID' &&
          source != null &&
          source.isNotEmpty &&
          json['observation_date'] == today,
    );
  }
}

class MarketServiceException implements Exception {
  final String message;

  const MarketServiceException(this.message);

  @override
  String toString() => message;
}

/// Display-only fallback. Never return saved rows to the financial service.
class DistrictPriceCache {
  static final _changes = StreamController<(String, String)>.broadcast();
  static Stream<(String, String)> get changes => _changes.stream;
  static String _key(String state, String district) =>
      'market_reference_v1:${ApiConfig.baseUrl}:${jsonEncode([
            state,
            district
          ])}';

  static Future<void> write(String state, String district, List rows,
      {bool partial = false}) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      if (rows.isEmpty) {
        if (!partial && await prefs.remove(_key(state, district))) {
          _changes.add((state, district));
        }
        return;
      }
      final old = <Map>[];
      try {
        final stored =
            jsonDecode(prefs.getString(_key(state, district)) ?? '[]');
        if (stored is List) old.addAll(stored.whereType<Map>());
      } on FormatException {
        // A valid refresh replaces an unreadable snapshot.
      }
      final selected = [...rows.whereType<Map>(), ...old]
          .where((r) =>
              r['state'] == state &&
              r['district'] == district &&
              r['validation_status'] == 'VALID')
          .map((r) => {
                for (final k in [
                  'crop',
                  'price',
                  'unit',
                  'mandi',
                  'grade',
                  'variety',
                  'official_source',
                  'observation_date',
                  'state',
                  'district',
                  'validation_status'
                ])
                  k: r[k]
              })
          .toList();
      // A crop-specific response may finish after a district refresh.
      // Merge by grade and date so neither erases newer or unrelated quotes.
      final cutoff = MarketPrice.indiaTime(DateTime.now())
          .subtract(const Duration(days: 7))
          .toIso8601String()
          .split('T')
          .first;
      final latest = <String, Map>{};
      for (final row in selected) {
        try {
          final price = MarketPrice.fromJson(Map<String, dynamic>.from(row));
          if (price.observationDate!.compareTo(cutoff) < 0 ||
              price.source?.isNotEmpty != true) {
            continue;
          }
          final key = jsonEncode([
            price.crop,
            price.mandi,
            price.grade,
            price.variety,
            price.unit
          ]).toLowerCase();
          final prior = latest[key];
          if (prior == null ||
              price.observationDate!.compareTo(prior['observation_date']) > 0) {
            latest[key] = row;
          }
        } on FormatException {
          continue;
        }
      }
      final ordered = latest.values.toList()
        ..sort((a, b) =>
            (b['observation_date'] as String).compareTo(a['observation_date']));
      if (ordered.isNotEmpty) {
        if (await prefs.setString(
            _key(state, district), jsonEncode(ordered.take(1500).toList()))) {
          _changes.add((state, district));
        }
      }
    } catch (_) {/* A storage failure must not hide the online response. */}
  }

  static Future<List<MarketPrice>> read(
      String state, String district, String crop) async {
    final result = <MarketPrice>[];
    try {
      final prefs = await SharedPreferences.getInstance();
      final rows =
          jsonDecode(prefs.getString(_key(state, district)) ?? '[]') as List;
      final cutoff = MarketPrice.indiaTime(DateTime.now())
          .subtract(const Duration(days: 7))
          .toIso8601String()
          .split('T')
          .first;
      for (final row in rows.whereType<Map<String, dynamic>>()) {
        if (row['district'] != district ||
            row['state'] != state ||
            row['validation_status'] != 'VALID') {
          continue;
        }
        try {
          final price = MarketPrice.fromJson({...row, 'is_live': false});
          if (price.observationDate!.compareTo(cutoff) >= 0 &&
              price.source?.isNotEmpty == true &&
              price.crop.toLowerCase().contains(crop.trim().toLowerCase())) {
            result.add(price);
          }
        } on FormatException {
          continue;
        }
      }
    } catch (_) {
      return const [];
    }
    return result;
  }
}

class ReportingDistrict {
  final String state, district, latest;
  final int markets, commodities;
  const ReportingDistrict(
      this.state, this.district, this.latest, this.markets, this.commodities);

  static List<ReportingDistrict> parse(List rows, DateTime now) {
    final day = MarketPrice.indiaTime(now);
    final today = day.toIso8601String().split('T').first;
    final cutoff = day
        .subtract(const Duration(days: 7))
        .toIso8601String()
        .split('T')
        .first;
    final result = <ReportingDistrict>[];
    for (final r in rows.whereType<Map>()) {
      final date = r['latest'];
      if (date is! String ||
          date.compareTo(today) > 0 ||
          date.compareTo(cutoff) < 0 ||
          DateTime.tryParse(date)?.toIso8601String().split('T').first != date ||
          r['state'] is! String ||
          r['district'] is! String ||
          r['state'].trim().isEmpty ||
          r['district'].trim().isEmpty ||
          r['markets'] is! int ||
          r['markets'] < 1 ||
          r['commodities'] is! int ||
          r['commodities'] < 1) {
        continue;
      }
      result.add(ReportingDistrict(
          r['state'], r['district'], date, r['markets'], r['commodities']));
    }
    return result
      ..sort((a, b) {
        final byDay = b.latest.compareTo(a.latest);
        if (byDay != 0) return byDay;
        return a.state == b.state
            ? a.district.compareTo(b.district)
            : a.state.compareTo(b.state);
      });
  }
}

class MarketService {
  const MarketService();

  static String get _directoryKey => 'market_directory_v1:${ApiConfig.baseUrl}';

  Future<List<ReportingDistrict>> savedDirectory() async {
    try {
      final raw =
          (await SharedPreferences.getInstance()).getString(_directoryKey);
      if (raw != null) {
        return ReportingDistrict.parse(jsonDecode(raw) as List, DateTime.now());
      }
    } catch (_) {/* An unreadable cache must not block a refresh. */}
    return const [];
  }

  Future<({List<ReportingDistrict> rows, bool saved})> directory() async {
    final key = _directoryKey;
    try {
      final data = decodeJsonUtf8(await _get('/api/v1/market/reporting', {}));
      final raw = data['districts'] as List;
      final rows = ReportingDistrict.parse(raw, DateTime.now());
      if (raw.isNotEmpty && rows.isEmpty) throw const FormatException();
      try {
        await (await SharedPreferences.getInstance())
            .setString(key, jsonEncode(raw));
      } catch (_) {/* Online reports still work without storage. */}
      return (rows: rows, saved: false);
    } catch (_) {
      final rows = await savedDirectory();
      if (rows.isNotEmpty) return (rows: rows, saved: true);
      throw const MarketServiceException('Market directory unavailable');
    }
  }

  static final _refreshing = <String>{};
  Future<void> warmDistrict(String state, String district) async {
    if (state.trim().isEmpty || district.trim().isEmpty) return;
    final key = 'refresh:${DistrictPriceCache._key(state, district)}';
    if (!_refreshing.add(key)) return;
    try {
      final prefs = await SharedPreferences.getInstance();
      final previous = DateTime.tryParse(prefs.getString(key) ?? '');
      final now = MarketPrice.indiaTime(DateTime.now());
      if (previous != null &&
          !now.isBefore(previous) &&
          now.day == previous.day &&
          now.difference(previous) < const Duration(hours: 3)) {
        return;
      }
      final rows = await fetchMandiPrices(district, '', state: state);
      if (rows.any((row) =>
          row.validated && row.district == district && row.state == state)) {
        await prefs.setString(key, now.toIso8601String());
      }
    } catch (_) {/* Keep dated prices when the phone loses signal. */} finally {
      _refreshing.remove(key);
    }
  }

  static final _pending = <String, Future<List<MarketPrice>>>{};

  Future<List<MarketPrice>> fetchMandiPrices(
    String district,
    String crop, {
    String? state,
  }) async {
    final query = <String, String>{};
    if (state != null && state.trim().isNotEmpty) query['state'] = state.trim();
    if (district.trim().isNotEmpty) query['district'] = district.trim();
    if (crop.trim().isNotEmpty) query['crop'] = crop.trim();
    // The daily district view needs only the same week kept on the phone.
    // Explicit crop searches still include the last known older observation.
    if (query.containsKey('district') && !query.containsKey('crop')) {
      query['recent_only'] = 'true';
    }
    final key = jsonEncode([ApiConfig.baseUrl, query]);
    final pending = _pending.putIfAbsent(
        key,
        () => _getList('/api/v1/market/prices', query).whenComplete(() {
              _pending.remove(key);
            }));
    return List.of(await pending);
  }

  Future<List<MarketPrice>> searchCrops(String query) async {
    if (query.trim().isEmpty) return const [];
    return _getList('/api/v1/market/search', {'query': query.trim()});
  }

  Future<List<Map<String, dynamic>>> getPriceHistory(String crop) async {
    if (crop.trim().isEmpty) return const [];
    final response =
        await _get('/api/v1/market/history', {'crop': crop.trim()});
    final decoded = decodeJsonUtf8(response);
    final values = decoded is List
        ? decoded
        : decoded is Map<String, dynamic>
            ? (decoded['history'] ?? decoded['items'] ?? [])
            : [];
    return values
        .whereType<Map>()
        .map((item) => Map<String, dynamic>.from(item))
        .toList();
  }

  Future<List<MarketPrice>> _getList(
    String path,
    Map<String, String> query,
  ) async {
    final response = await _get(path, query);
    final decoded = decodeJsonUtf8(response);
    final values = decoded is List
        ? decoded
        : decoded is Map<String, dynamic>
            ? (decoded['prices'] ??
                decoded['items'] ??
                decoded['results'] ??
                [])
            : [];
    if (values is! List) {
      throw const MarketServiceException('The market response was invalid.');
    }
    final quotes = <MarketPrice>[];
    for (final item in values.whereType<Map>()) {
      try {
        quotes.add(MarketPrice.fromJson(Map<String, dynamic>.from(item)));
      } on FormatException {
        continue;
      }
    }
    if (path == '/api/v1/market/prices' &&
        query.containsKey('district') &&
        query.containsKey('state') &&
        decoded is List &&
        values.isNotEmpty) {
      await DistrictPriceCache.write(
          query['state']!, query['district']!, values,
          partial: query.containsKey('crop'));
    }
    return quotes;
  }

  Future<http.Response> _get(String path, Map<String, String> query) async {
    final uri =
        Uri.parse('${ApiConfig.baseUrl}$path').replace(queryParameters: query);
    try {
      final response = await http.get(uri).timeout(Duration(
          seconds: path == '/api/v1/market/prices' ||
                  path == '/api/v1/market/reporting'
              ? 100
              : 10));
      if (response.statusCode < 200 || response.statusCode >= 300) {
        throw MarketServiceException(
          'Market service returned status ${response.statusCode}.',
        );
      }
      return response;
    } on MarketServiceException {
      rethrow;
    } catch (_) {
      throw const MarketServiceException(
        'Unable to reach the market service. Check your connection and try again.',
      );
    }
  }
}
