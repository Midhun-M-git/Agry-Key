import 'dart:convert';
import 'package:http/http.dart' as http;
import '../core/api_config.dart';
import 'token_service.dart';
import '../utils/http_json.dart';

class OrderModel {
  final int id;
  final int buyerId;
  final String? buyerName;
  final int farmerId;
  final String? farmerName;
  final int productId;
  final String productName;
  final double quantity;
  final String unit;
  final double pricePerUnit;
  final double totalAmount;
  final String? deliveryAddress;
  final String? notes;
  final String status;
  final DateTime? createdAt;

  OrderModel({
    required this.id,
    required this.buyerId,
    this.buyerName,
    required this.farmerId,
    this.farmerName,
    required this.productId,
    required this.productName,
    required this.quantity,
    required this.unit,
    required this.pricePerUnit,
    required this.totalAmount,
    this.deliveryAddress,
    this.notes,
    required this.status,
    this.createdAt,
  });

  factory OrderModel.fromJson(Map<String, dynamic> json) {
    return OrderModel(
      id: json['id'] as int? ?? 0,
      buyerId: json['buyer_id'] as int? ?? 0,
      buyerName: json['buyer_name'] as String?,
      farmerId: json['farmer_id'] as int? ?? 0,
      farmerName: json['farmer_name'] as String?,
      productId: json['product_id'] as int? ?? 0,
      productName: json['product_name'] as String? ?? 'Agricultural Produce',
      quantity: (json['quantity'] as num?)?.toDouble() ?? 1.0,
      unit: json['unit'] as String? ?? 'kg',
      pricePerUnit: (json['price_per_unit'] as num?)?.toDouble() ?? 0.0,
      totalAmount: (json['total_amount'] as num?)?.toDouble() ?? 0.0,
      deliveryAddress: json['delivery_address'] as String?,
      notes: json['notes'] as String?,
      status: json['status'] as String? ?? 'PENDING',
      createdAt: json['created_at'] != null ? DateTime.tryParse(json['created_at'].toString()) : null,
    );
  }
}

class OrdersService {
  static Future<Map<String, String>> _headers() async {
    final headers = <String, String>{
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    };
    final token = await TokenService.getAccessToken();
    if (token != null && token.isNotEmpty) {
      headers['Authorization'] = 'Bearer $token';
    }
    return headers;
  }

  static Future<List<OrderModel>> getOrders() async {
    try {
      final headers = await _headers();
      final res = await http
          .get(Uri.parse('${ApiConfig.baseUrl}/api/v1/orders'), headers: headers)
          .timeout(const Duration(seconds: 10));

      if (res.statusCode == 200) {
        final List<dynamic> decoded = decodeJsonUtf8(res);
        return decoded.map((o) => OrderModel.fromJson(o as Map<String, dynamic>)).toList();
      }
    } catch (_) {}
    return [];
  }

  static Future<OrderModel> createOrder({
    required int productId,
    required double quantity,
    required String deliveryAddress,
    String? notes,
  }) async {
    final headers = await _headers();
    final res = await http
        .post(
          Uri.parse('${ApiConfig.baseUrl}/api/v1/orders'),
          headers: headers,
          body: jsonEncode({
            'product_id': productId,
            'quantity': quantity,
            'delivery_address': deliveryAddress,
            if (notes != null && notes.trim().isNotEmpty) 'notes': notes.trim(),
          }),
        )
        .timeout(const Duration(seconds: 12));

    if (res.statusCode != 201) {
      var message = 'Order could not be placed (${res.statusCode}).';
      try {
        final body = decodeJsonUtf8(res);
        if (body is Map && body['detail'] is String) {
          message = body['detail'] as String;
        }
      } catch (_) {}
      throw Exception(message);
    }

    final decoded = decodeJsonUtf8(res);
    if (decoded is! Map<String, dynamic>) {
      throw Exception('The server returned an invalid order response.');
    }
    final order = OrderModel.fromJson(decoded);
    if (order.id <= 0 || order.totalAmount <= 0) {
      throw Exception('The server did not confirm a valid order.');
    }
    return order;
  }

  static Future<OrderModel?> getOrder(int orderId) async {
    try {
      final headers = await _headers();
      final res = await http
          .get(Uri.parse('${ApiConfig.baseUrl}/api/v1/orders/$orderId'), headers: headers)
          .timeout(const Duration(seconds: 10));

      if (res.statusCode == 200) {
        return OrderModel.fromJson(decodeJsonUtf8(res) as Map<String, dynamic>);
      }
    } catch (_) {}
    return null;
  }

  static Future<OrderModel?> updateStatus(int orderId, String newStatus) async {
    try {
      final headers = await _headers();
      final res = await http
          .put(
            Uri.parse('${ApiConfig.baseUrl}/api/v1/orders/$orderId/status'),
            headers: headers,
            body: jsonEncode({'status': newStatus}),
          )
          .timeout(const Duration(seconds: 10));

      if (res.statusCode == 200) {
        return OrderModel.fromJson(decodeJsonUtf8(res) as Map<String, dynamic>);
      }
    } catch (_) {}
    return null;
  }

  static Future<Set<int>> getReviewedOrderIds() async {
    try {
      final headers = await _headers();
      final res = await http
          .get(
            Uri.parse('${ApiConfig.baseUrl}/api/v1/services/reviews/my-order-ids'),
            headers: headers,
          )
          .timeout(const Duration(seconds: 10));
      if (res.statusCode == 200) {
        final decoded = decodeJsonUtf8(res);
        if (decoded is Map<String, dynamic>) {
          final list = decoded['reviewed_order_ids'] as List<dynamic>? ?? [];
          return list.map((e) => (e as num).toInt()).toSet();
        }
      }
    } catch (_) {}
    return <int>{};
  }

  static Future<Map<String, dynamic>> submitReview({
    required int orderId,
    required int rating,
    String? comment,
  }) async {
    final headers = await _headers();
    final trimmed = comment?.trim() ?? '';
    final res = await http
        .post(
          Uri.parse('${ApiConfig.baseUrl}/api/v1/services/reviews'),
          headers: headers,
          body: jsonEncode({
            'order_id': orderId,
            'rating': rating,
            if (trimmed.isNotEmpty) 'comment': trimmed,
          }),
        )
        .timeout(const Duration(seconds: 12));

    if (res.statusCode != 201) {
      var message = 'Review could not be submitted (${res.statusCode}).';
      try {
        final body = decodeJsonUtf8(res);
        if (body is Map && body['detail'] is String) {
          message = body['detail'] as String;
        }
      } catch (_) {}
      throw Exception(message);
    }

    final decoded = decodeJsonUtf8(res);
    if (decoded is! Map<String, dynamic>) {
      throw Exception('The server returned an invalid review response.');
    }
    return decoded;
  }
}
