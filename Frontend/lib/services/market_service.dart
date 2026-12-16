
import 'package:http/http.dart' as http;

import '../core/api_config.dart';
import '../utils/http_json.dart';

class MarketPrice {
  final String crop;
  final double price;
  final String unit;
  final double? changePercent;
  final String? mandi;
  final String? source;
  final String? observationDate;
  final bool isLive;

  const MarketPrice({
    required this.crop,
    required this.price,
    required this.unit,
    this.changePercent,
    this.mandi,
    this.source,
    this.observationDate,
    this.isLive = false,
  });

  bool get isUp => (changePercent ?? 0) >= 0;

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
    return MarketPrice(
      crop:
          '${json['crop'] ?? json['commodity'] ?? json['name'] ?? 'Unknown crop'}',
      price: price,
      unit: unit,
      changePercent: rawChange is num
          ? rawChange.toDouble()
          : double.tryParse('${rawChange ?? ''}'),
      mandi: json['mandi']?.toString() ?? json['mandi_name']?.toString(),
      source: json['official_source']?.toString() ?? json['source']?.toString(),
      observationDate: json['observation_date']?.toString(),
      isLive: json['is_live'] == true,
    );
  }
}

class MarketServiceException implements Exception {
  final String message;

  const MarketServiceException(this.message);

  @override
  String toString() => message;
}

class MarketService {
  const MarketService();

  Future<List<MarketPrice>> fetchMandiPrices(
    String district,
    String crop,
  ) async {
    final query = <String, String>{};
    if (district.trim().isNotEmpty) query['district'] = district.trim();
    if (crop.trim().isNotEmpty) query['crop'] = crop.trim();
    return _getList('/api/v1/market/prices', query);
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
    return quotes;
  }

  Future<http.Response> _get(String path, Map<String, String> query) async {
    final uri =
        Uri.parse('${ApiConfig.baseUrl}$path').replace(queryParameters: query);
    try {
      final response = await http.get(uri).timeout(const Duration(seconds: 10));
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
