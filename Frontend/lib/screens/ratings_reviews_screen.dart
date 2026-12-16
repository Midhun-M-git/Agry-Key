import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import '../core/api_config.dart';
import '../utils/http_json.dart';

class RatingsReviewsScreen extends StatefulWidget {
  const RatingsReviewsScreen({super.key});

  @override
  State<RatingsReviewsScreen> createState() => _RatingsReviewsScreenState();
}

class _RatingsReviewsScreenState extends State<RatingsReviewsScreen> {
  double? _trustScore;
  int _completedOrders = 0;
  int _reviewsCount = 0;
  List<Map<String, dynamic>> _reviews = [];
  bool _isLoading = true;
  String? _errorMessage;

  @override
  void initState() {
    super.initState();
    _fetchReviews();
  }

  Future<void> _fetchReviews() async {
    setState(() => _isLoading = true);
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/services/reviews');
      final response = await http.get(uri).timeout(const Duration(seconds: 10));

      if (response.statusCode == 200) {
        final data = decodeJsonUtf8(response) as Map<String, dynamic>;
        if (!mounted) return;
        setState(() {
          _trustScore = (data['farmer_trust_score'] as num?)?.toDouble();
          _completedOrders =
              (data['completed_orders_count'] as num?)?.toInt() ?? 0;
          _reviewsCount = (data['reviews_count'] as num?)?.toInt() ?? 0;
          _reviews = (data['reviews'] as List<dynamic>? ?? [])
              .map((e) => Map<String, dynamic>.from(e as Map))
              .toList();
          _isLoading = false;
          _errorMessage = null;
        });
        return;
      }
    } catch (_) {}

    if (mounted) {
      setState(() {
        _isLoading = false;
        _errorMessage =
            'Reviews could not be loaded. Check your connection and try again.';
      });
    }
  }

  Widget reviewCard(Map<String, dynamic> r) {
    final name = r["name"] ?? 'Buyer';
    final review = r["review"] ?? "";
    final rating = (r["rating"] as num?)?.toDouble() ?? 0.0;
    final verified = r["verified"] as bool? ?? false;
    final date = (r["date"] ?? "").toString();
    final productName = (r["product_name"] ?? "").toString().trim();

    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      elevation: 2,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                CircleAvatar(
                  backgroundColor: Colors.green.shade100,
                  radius: 20,
                  child: const Icon(Icons.person, color: Colors.green),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(name,
                          style: const TextStyle(
                              fontWeight: FontWeight.bold, fontSize: 15)),
                      if (date.isNotEmpty)
                        Text(date,
                            style: const TextStyle(
                                color: Color(0xFF475569), fontSize: 12)),
                    ],
                  ),
                ),
                if (verified)
                  Row(
                    children: [
                      const Icon(Icons.verified, color: Colors.blue, size: 16),
                      const SizedBox(width: 4),
                      Text("Verified Sale",
                          style: TextStyle(
                              color: Colors.blue.shade700, fontSize: 11)),
                    ],
                  ),
              ],
            ),
            const SizedBox(height: 8),
            Row(
              children: List.generate(
                5,
                (index) => Icon(
                  index < rating ? Icons.star : Icons.star_border,
                  color: Colors.amber,
                  size: 18,
                ),
              ),
            ),
            if (productName.isNotEmpty) ...[
              const SizedBox(height: 6),
              Text(
                productName,
                style: const TextStyle(
                  color: Color(0xFF475569),
                  fontSize: 12,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
            if (review.toString().trim().isNotEmpty) ...[
              const SizedBox(height: 6),
              Text(review.toString(),
                  style: TextStyle(color: Colors.grey.shade800, height: 1.3)),
            ],
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text("Ratings & Trust Score"),
        backgroundColor: Colors.green,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: _fetchReviews,
          ),
        ],
      ),
      body: _isLoading
          ? const Center(child: CircularProgressIndicator(color: Colors.green))
          : RefreshIndicator(
              onRefresh: _fetchReviews,
              color: Colors.green,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  Card(
                    color: Colors.green.shade50,
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(16)),
                    child: Padding(
                      padding: const EdgeInsets.all(18),
                      child: Column(
                        children: [
                          const Text(
                            "Platform Trust & Reliability",
                            style: TextStyle(
                                fontSize: 16, fontWeight: FontWeight.bold),
                          ),
                          const SizedBox(height: 10),
                          Row(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Text(
                                _trustScore?.toStringAsFixed(1) ?? '—',
                                style: const TextStyle(
                                  fontSize: 34,
                                  color: Colors.green,
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                              const SizedBox(width: 6),
                              const Icon(Icons.star,
                                  color: Colors.amber, size: 30),
                            ],
                          ),
                          const SizedBox(height: 4),
                          Text(
                            _reviewsCount > 0
                                ? "$_reviewsCount Verified Reviews · $_completedOrders Delivered Orders"
                                : "$_completedOrders Completed Direct-Trade Deliveries",
                            style: const TextStyle(
                                color: Color(0xFF475569), fontSize: 13),
                          ),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(height: 18),
                  const Text(
                    "Buyer reviews",
                    style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 10),
                  if (_errorMessage != null)
                    Card(
                      child: ListTile(
                        leading:
                            const Icon(Icons.wifi_off, color: Colors.orange),
                        title: Text(_errorMessage!),
                        trailing: IconButton(
                            icon: const Icon(Icons.refresh),
                            onPressed: _fetchReviews),
                      ),
                    )
                  else if (_reviews.isEmpty)
                    const Card(
                        child: ListTile(
                            title: Text('No buyer reviews are available yet.')))
                  else
                    ..._reviews.map((r) => reviewCard(r)),
                ],
              ),
            ),
    );
  }
}
