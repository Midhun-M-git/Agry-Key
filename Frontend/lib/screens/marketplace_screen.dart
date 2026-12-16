import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import '../core/api_config.dart';
import '../utils/localization.dart';
import 'create_listing_screen.dart';
import 'place_order_screen.dart';
import 'product_details_screen.dart';
import '../utils/http_json.dart';

class MarketplaceScreen extends StatefulWidget {
  const MarketplaceScreen({super.key});

  @override
  State<MarketplaceScreen> createState() => _MarketplaceScreenState();
}

class _MarketplaceScreenState extends State<MarketplaceScreen> {
  final TextEditingController _searchController = TextEditingController();
  List<Map<String, dynamic>> _products = [];
  bool _isLoading = true;
  String? _errorMessage;
  String _selectedSector = "ALL";

  final List<String> _sectors = [
    "ALL",
    "CROPS",
    "DAIRY",
    "AQUACULTURE",
    "POULTRY",
    "LIVESTOCK"
  ];

  @override
  void initState() {
    super.initState();
    _fetchProducts();
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _fetchProducts() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final queryParams = <String, String>{};
      if (_selectedSector != "ALL") {
        queryParams['sector'] = _selectedSector;
      }
      final search = _searchController.text.trim();
      if (search.isNotEmpty) {
        queryParams['crop_type'] = search;
      }

      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/marketplace/products')
          .replace(
              queryParameters: queryParams.isNotEmpty ? queryParams : null);

      final response = await http.get(uri);
      if (response.statusCode >= 200 && response.statusCode < 300) {
        final decoded = decodeJsonUtf8(response);
        if (!mounted) return;
        setState(() {
          _products = (decoded as List)
              .map((e) => Map<String, dynamic>.from(e))
              .toList();
          _isLoading = false;
        });
      } else {
        throw Exception("Failed to load products: ${response.statusCode}");
      }
    } catch (e) {
      debugPrint('[MarketplaceScreen] Failed to load products: $e');
      if (mounted) {
        setState(() {
          _products = [];
          _errorMessage =
              'Marketplace could not be loaded. Check your connection and retry.';
          _isLoading = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF7FAF7),
      appBar: AppBar(
        title: Text(
          L10n.get(
            "Direct Multi-Sector Marketplace",
            "നേരിട്ടുള്ള വിപണി",
            "प्रत्यक्ष बहु-क्षेत्र बाजार",
            "நேரடி பல துறை சந்தை",
          ),
          style: const TextStyle(fontWeight: FontWeight.bold),
        ),
        backgroundColor: Colors.green.shade800,
        foregroundColor: Colors.white,
      ),
      body: Column(
        children: [
          // Search & Filters Header
          Container(
            padding: const EdgeInsets.all(12),
            color: Colors.white,
            child: Column(
              children: [
                TextField(
                  controller: _searchController,
                  onSubmitted: (_) => _fetchProducts(),
                  decoration: InputDecoration(
                    prefixIcon: const Icon(Icons.search, color: Colors.green),
                    suffixIcon: IconButton(
                      icon: const Icon(Icons.send, color: Colors.green),
                      onPressed: _fetchProducts,
                    ),
                    hintText: "Search produce by crop, fish, milk...",
                    contentPadding: const EdgeInsets.symmetric(vertical: 12),
                    border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(10)),
                  ),
                ),
                const SizedBox(height: 10),
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: _sectors.map((sec) {
                      final isSel = _selectedSector == sec;
                      return Padding(
                        padding: const EdgeInsets.only(right: 8),
                        child: ChoiceChip(
                          label: Text(sec),
                          selected: isSel,
                          selectedColor: Colors.green.shade100,
                          labelStyle: TextStyle(
                            color:
                                isSel ? Colors.green.shade900 : Colors.black87,
                            fontWeight:
                                isSel ? FontWeight.bold : FontWeight.normal,
                          ),
                          onSelected: (val) {
                            if (val) {
                              setState(() => _selectedSector = sec);
                              _fetchProducts();
                            }
                          },
                        ),
                      );
                    }).toList(),
                  ),
                ),
              ],
            ),
          ),

          // Listings Feed
          Expanded(
            child: _isLoading
                ? const Center(child: CircularProgressIndicator())
                : RefreshIndicator(
                    onRefresh: _fetchProducts,
                    child: _products.isEmpty
                        ? Center(
                            child: _errorMessage != null
                                ? Column(
                                    mainAxisSize: MainAxisSize.min,
                                    children: [
                                      Text(_errorMessage!,
                                          textAlign: TextAlign.center),
                                      const SizedBox(height: 12),
                                      OutlinedButton.icon(
                                        onPressed: _fetchProducts,
                                        icon: const Icon(Icons.refresh),
                                        label: const Text('Retry'),
                                      ),
                                    ],
                                  )
                                : Text(
                                    L10n.get(
                                      "No data available at this time.",
                                      "നിലവിൽ വിവരങ്ങൾ ലഭ്യമല്ല.",
                                      "इस समय कोई डेटा उपलब्ध नहीं है।",
                                      "இந்த நேரத்தில் தரவு எதுவும் கிடைக்கவில்லை.",
                                    ),
                                    style: const TextStyle(
                                        color: Colors.grey, fontSize: 15),
                                  ),
                          )
                        : ListView.builder(
                            padding: const EdgeInsets.all(12),
                            itemCount: _products.length,
                            itemBuilder: (context, index) {
                              final item = _products[index];
                              return _buildProductCard(item);
                            },
                          ),
                  ),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        backgroundColor: Colors.green.shade700,
        foregroundColor: Colors.white,
        icon: const Icon(Icons.add),
        label: const Text("Post Listing"),
        onPressed: () async {
          final res = await Navigator.push(
            context,
            MaterialPageRoute(builder: (_) => const CreateListingScreen()),
          );
          if (res == true) _fetchProducts();
        },
      ),
    );
  }

  Widget _buildProductCard(Map<String, dynamic> item) {
    final name = item["name"] ?? item["crop_type"] ?? "Produce listing";
    final sector = item["sector"] ?? "CROPS";
    final grade = item["quality_grade"] as String?;
    final district = item["district"] ?? "";
    final quantity = (item["quantity"] as num?)?.toDouble() ?? 0.0;
    final unit = item["unit"] ?? "kg";
    final price = (item["price_per_unit"] as num?)?.toDouble() ?? 0.0;
    final seller = (item["farmer_name"] as String?)?.trim().isNotEmpty == true
        ? (item["farmer_name"] as String).trim()
        : "not provided";
    final productId = int.tryParse('${item["id"] ?? ''}');

    IconData sectorIcon = Icons.grass;
    if (sector == "DAIRY") sectorIcon = Icons.water_drop;
    if (sector == "AQUACULTURE") sectorIcon = Icons.set_meal;
    if (sector == "POULTRY") sectorIcon = Icons.egg;
    if (sector == "LIVESTOCK") sectorIcon = Icons.pets;

    return Card(
      elevation: 2,
      margin: const EdgeInsets.only(bottom: 12),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () {
          Navigator.push(
            context,
            MaterialPageRoute(
              builder: (_) => ProductDetailsScreen(product: item),
            ),
          );
        },
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  CircleAvatar(
                    backgroundColor: Colors.green.shade50,
                    radius: 24,
                    child: Icon(sectorIcon, color: Colors.green.shade800),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          name,
                          style: const TextStyle(
                              fontSize: 16, fontWeight: FontWeight.bold),
                        ),
                        const SizedBox(height: 3),
                        Text(
                          "Seller: $seller • $district",
                          style:
                              const TextStyle(fontSize: 12, color: Colors.grey),
                        ),
                      ],
                    ),
                  ),
                  if (grade?.trim().isNotEmpty == true)
                    Container(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 8, vertical: 4),
                      decoration: BoxDecoration(
                        color: Colors.green.shade50,
                        borderRadius: BorderRadius.circular(6),
                        border: Border.all(color: Colors.green.shade300),
                      ),
                      child: Text(
                        "Seller stated grade: $grade",
                        style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.bold,
                          color: Colors.green.shade800,
                        ),
                      ),
                    ),
                ],
              ),
              const Divider(height: 20),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        quantity <= 0
                            ? "Available quantity not provided"
                            : "Available: $quantity $unit",
                        style: const TextStyle(
                            fontSize: 12, color: Colors.black54),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        price <= 0
                            ? "Price not provided"
                            : "INR $price / $unit",
                        style: TextStyle(
                          fontSize: 16,
                          fontWeight: FontWeight.bold,
                          color: Colors.green.shade900,
                        ),
                      ),
                    ],
                  ),
                  Row(
                    children: [
                      TextButton(
                        onPressed: () {
                          Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) =>
                                  ProductDetailsScreen(product: item),
                            ),
                          );
                        },
                        child: const Text("Details",
                            style: TextStyle(color: Colors.green)),
                      ),
                      const SizedBox(width: 6),
                      ElevatedButton.icon(
                        onPressed:
                            productId == null || productId <= 0 || price <= 0
                                ? null
                                : () {
                                    Navigator.push(
                                      context,
                                      MaterialPageRoute(
                                        builder: (_) => PlaceOrderScreen(
                                          productId: productId,
                                          pricePerKg: price,
                                          productName: name,
                                          unit: unit,
                                          farmerName: seller,
                                        ),
                                      ),
                                    );
                                  },
                        icon: const Icon(Icons.shopping_bag, size: 16),
                        label: const Text("Order Now"),
                        style: ElevatedButton.styleFrom(
                          backgroundColor: Colors.green.shade700,
                          foregroundColor: Colors.white,
                          shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(8)),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
