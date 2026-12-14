import 'package:flutter/material.dart';
import 'chat_farmer_screen.dart';
import 'place_order_screen.dart';

/// Displays listing fields passed by the caller; only a server listing ID can enable ordering.
class BuyerDetailsScreen extends StatelessWidget {
  final String crop;
  final String farmer;
  final String quantity;
  final String location;
  final String price;
  final int? productId;
  final String? farmerPhone;

  const BuyerDetailsScreen({
    super.key,
    required this.crop,
    required this.farmer,
    required this.quantity,
    required this.location,
    required this.price,
    this.productId,
    this.farmerPhone,
  });

  @override
  Widget build(BuildContext context) {
    final parsedPrice =
        double.tryParse(price.replaceAll(RegExp(r'[^0-9.]'), ''));
    final canOrder = productId != null &&
        productId! > 0 &&
        parsedPrice != null &&
        parsedPrice > 0;
    String provided(String value, String fallback) =>
        value.trim().isEmpty ? fallback : value.trim();

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
          title: Text(provided(crop, 'Listing details')),
          backgroundColor: Colors.green.shade800,
          foregroundColor: Colors.white),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: Column(
              children: [
                ListTile(
                    leading: const Icon(Icons.grass, color: Colors.green),
                    title: Text(provided(crop, 'Crop not provided'))),
                ListTile(
                    leading: const Icon(Icons.person_outline),
                    title: Text(provided(farmer, 'Seller not provided'))),
                ListTile(
                    leading: const Icon(Icons.location_on_outlined),
                    title: Text(provided(location, 'Location not provided'))),
                ListTile(
                    leading: const Icon(Icons.inventory_2_outlined),
                    title: Text(provided(quantity, 'Quantity not provided'))),
                ListTile(
                    leading: const Icon(Icons.currency_rupee),
                    title: Text(provided(price, 'Price not provided'))),
              ],
            ),
          ),
          const SizedBox(height: 16),
          ElevatedButton.icon(
            onPressed: !canOrder
                ? null
                : () => Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => PlaceOrderScreen(
                        productId: productId,
                        productName: crop,
                        pricePerKg: parsedPrice,
                        unit: 'kg',
                        farmerName: farmer,
                      ),
                    )),
            icon: const Icon(Icons.shopping_cart_checkout),
            label: const Text('Place order'),
          ),
          if (!canOrder)
            const Padding(
              padding: EdgeInsets.only(top: 8),
              child: Text(
                  'Ordering is unavailable because this page has no valid marketplace product ID and price.',
                  textAlign: TextAlign.center),
            ),
          const SizedBox(height: 8),
          OutlinedButton.icon(
            onPressed: farmerPhone?.trim().isNotEmpty == true
                ? () => Navigator.push(
                    context,
                    MaterialPageRoute(
                        builder: (_) => ChatFarmerScreen(
                              farmerName: farmer,
                              farmerPhone: farmerPhone,
                              productName: crop,
                              farmerLocation: location,
                            )))
                : null,
            icon: const Icon(Icons.sms_outlined),
            label: const Text('Contact seller by SMS'),
          ),
        ],
      ),
    );
  }
}
