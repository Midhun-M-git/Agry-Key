import 'package:flutter/material.dart';
import 'place_order_screen.dart';

/// Details are displayed only when a real marketplace listing is supplied.
class CropDetailsScreen extends StatelessWidget {
  final Map<String, dynamic>? cropData;

  const CropDetailsScreen({super.key, this.cropData});

  @override
  Widget build(BuildContext context) {
    final item = cropData ?? const <String, dynamic>{};
    final name = item['name'] as String? ?? item['crop_type'] as String?;
    final price = (item['price_per_unit'] as num?)?.toDouble() ??
        (item['price'] as num?)?.toDouble();
    final unit = item['unit'] as String? ?? 'kg';
    final quantity = (item['quantity'] as num?)?.toDouble() ??
        (item['available_quantity_kg'] as num?)?.toDouble();
    final farmer = item['farmer_name'] as String? ?? item['farmer'] as String?;
    final location = item['district'] as String? ?? item['location'] as String?;
    final productId = int.tryParse('${item['id'] ?? ''}');
    final hasListing = name?.trim().isNotEmpty == true;

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: Colors.green.shade800,
        foregroundColor: Colors.white,
        title: Text(hasListing ? name! : 'Crop details'),
      ),
      body: !hasListing
          ? Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Icon(Icons.info_outline,
                        size: 48, color: Colors.green),
                    const SizedBox(height: 12),
                    const Text('No crop listing was provided.',
                        textAlign: TextAlign.center),
                    const SizedBox(height: 16),
                    OutlinedButton.icon(
                      onPressed: () =>
                          Navigator.of(context).pushNamed('/buyer'),
                      icon: const Icon(Icons.storefront),
                      label: const Text('Open marketplace'),
                    ),
                  ],
                ),
              ),
            )
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Card(
                  child: Column(
                    children: [
                      ListTile(
                          leading: const Icon(Icons.grass, color: Colors.green),
                          title: Text(name!)),
                      ListTile(
                          leading: const Icon(Icons.currency_rupee,
                              color: Colors.green),
                          title: Text(
                            price == null
                                ? 'Seller has not provided a price'
                                : '₹${price.toStringAsFixed(2)} / $unit',
                          )),
                      ListTile(
                          leading: const Icon(Icons.inventory_2,
                              color: Colors.green),
                          title: Text(
                            quantity == null
                                ? 'Available quantity not provided'
                                : '${quantity.toStringAsFixed(2)} $unit',
                          )),
                      ListTile(
                          leading: const Icon(Icons.person_outline),
                          title: Text(farmer ?? 'Seller name not provided')),
                      ListTile(
                          leading: const Icon(Icons.location_on_outlined),
                          title: Text(location ?? 'Location not provided')),
                      if ((item['quality_grade'] as String?)
                              ?.trim()
                              .isNotEmpty ==
                          true)
                        ListTile(
                            leading: const Icon(Icons.grade_outlined),
                            title: Text(
                                'Seller stated grade: ${item['quality_grade']}')),
                    ],
                  ),
                ),
                const SizedBox(height: 16),
                ElevatedButton.icon(
                  onPressed: productId == null ||
                          productId <= 0 ||
                          price == null ||
                          price <= 0
                      ? null
                      : () => Navigator.push(
                          context,
                          MaterialPageRoute(
                            builder: (_) => PlaceOrderScreen(
                              productId: productId,
                              productName: name,
                              pricePerKg: price,
                              unit: unit,
                              farmerName: farmer,
                            ),
                          )),
                  icon: const Icon(Icons.shopping_cart_checkout),
                  label: const Text('Place order'),
                ),
                if (productId == null || price == null || price <= 0)
                  const Padding(
                    padding: EdgeInsets.only(top: 8),
                    child: Text(
                        'Ordering is unavailable because this listing has no valid product ID or price.',
                        textAlign: TextAlign.center),
                  ),
              ],
            ),
    );
  }
}
