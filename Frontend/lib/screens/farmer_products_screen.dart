import 'package:flutter/material.dart';
import '../core/api_config.dart';
import '../services/api_service.dart';
import 'create_listing_screen.dart';
import '../utils/http_json.dart';

class FarmerProductsScreen extends StatefulWidget {
  const FarmerProductsScreen({super.key});

  @override
  State<FarmerProductsScreen> createState() => _FarmerProductsScreenState();
}

class _FarmerProductsScreenState extends State<FarmerProductsScreen> {
  List<Map<String, dynamic>> products = [];
  bool isLoading = true;
  String? errorMessage;

  @override
  void initState() {
    super.initState();
    _fetchMyProducts();
  }

  Future<void> _fetchMyProducts() async {
    setState(() {
      isLoading = true;
      errorMessage = null;
    });

    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/marketplace/my-listings');
      final res = await ApiService.requestWithAuth(method: 'GET', uri: uri);

      if (!mounted) return;
      if (res.statusCode == 200) {
        final list = decodeJsonUtf8(res) as List<dynamic>;
        setState(() {
          products = list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
          isLoading = false;
        });
        return;
      }
      setState(() {
        products = [];
        isLoading = false;
        errorMessage = res.statusCode == 401
            ? "Please sign in to view your produce listings."
            : "Could not load your listings (${res.statusCode}).";
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        products = [];
        isLoading = false;
        errorMessage = "Could not load your listings. Check your connection.";
      });
    }
  }

  Future<void> deleteProduct(int id, int index) async {
    bool deleted = false;
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/marketplace/products/$id');
      final res = await ApiService.requestWithAuth(method: 'DELETE', uri: uri);
      deleted = res.statusCode == 200 || res.statusCode == 204;
    } catch (_) {
      deleted = false;
    }

    if (!mounted) return;
    if (deleted) {
      setState(() {
        if (index >= 0 && index < products.length && products[index]['id'] == id) {
          products.removeAt(index);
        } else {
          products.removeWhere((p) => p['id'] == id);
        }
      });
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text("Listing removed from marketplace")),
      );
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          backgroundColor: Colors.red,
          content: Text("Could not remove listing. Please try again."),
        ),
      );
    }
  }

  Widget productCard(BuildContext context, int index) {
    final item = products[index];
    final title = item["crop_type"] ?? item["name"] ?? "Agricultural Produce";
    final price = item["price_per_unit"] ?? item["price"] ?? 0;
    final unit = item["price_unit"] ?? item["unit"] ?? "kg";
    final qty = item["quantity_available"] ?? item["quantity"] ?? 0;
    final id = item["id"] as int? ?? index;

    return Card(
      elevation: 3,
      margin: const EdgeInsets.only(bottom: 12),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Expanded(
                  child: Text(
                    "$title",
                    style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                  decoration: BoxDecoration(
                    color: Colors.green.shade50,
                    borderRadius: BorderRadius.circular(6),
                    border: Border.all(color: Colors.green.shade300),
                  ),
                  child: Text(
                    "₹$price / $unit",
                    style: TextStyle(
                      fontWeight: FontWeight.bold,
                      color: Colors.green.shade800,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            Text(
              "Available: $qty $unit • Grade ${item["quality_grade"] ?? "A"}",
              style: const TextStyle(color: Colors.black54),
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: () {
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(content: Text("Listing #$id active on public marketplace")),
                      );
                    },
                    icon: const Icon(Icons.check_circle_outline, size: 16),
                    label: const Text("Active"),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: ElevatedButton.icon(
                    onPressed: () => deleteProduct(id, index),
                    icon: const Icon(Icons.delete, size: 16),
                    label: const Text("Remove"),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: Colors.red.shade700,
                      foregroundColor: Colors.white,
                    ),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: const Color(0xFF163F26),
        foregroundColor: Colors.white,
        title: const Text("My Produce Listings"),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: _fetchMyProducts,
          ),
        ],
      ),
      floatingActionButton: products.isEmpty
          ? null
          : FloatingActionButton.extended(
              backgroundColor: const Color(0xFF163F26),
              foregroundColor: Colors.white,
              onPressed: () async {
                await Navigator.push(
                  context,
                  MaterialPageRoute(builder: (_) => const CreateListingScreen()),
                );
                _fetchMyProducts();
              },
              icon: const Icon(Icons.add),
              label: const Text("Add Listing"),
            ),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          children: [
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: const Color(0xFF163F26),
                borderRadius: BorderRadius.circular(12),
              ),
              child: Row(
                children: [
                  const Icon(Icons.inventory, color: Colors.white, size: 40),
                  const SizedBox(width: 12),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        "Marketplace Inventory",
                        style: TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold),
                      ),
                      Text(
                        "${products.length} active listings published",
                        style: const TextStyle(color: Colors.white70, fontSize: 13),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: 16),
            Expanded(
              child: isLoading
                  ? const Center(child: CircularProgressIndicator())
                  : products.isEmpty
                      ? Center(
                          child: Column(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              const Icon(Icons.eco_outlined, size: 60, color: Colors.grey),
                              const SizedBox(height: 12),
                              Text(errorMessage ?? "No listings published yet."),
                              const SizedBox(height: 12),
                              ElevatedButton(
                                onPressed: () async {
                                  await Navigator.push(
                                    context,
                                    MaterialPageRoute(builder: (_) => const CreateListingScreen()),
                                  );
                                  _fetchMyProducts();
                                },
                                child: const Text("Create First Listing"),
                              ),
                            ],
                          ),
                        )
                      : ListView.builder(
                          itemCount: products.length,
                          itemBuilder: productCard,
                        ),
            ),
          ],
        ),
      ),
    );
  }
}