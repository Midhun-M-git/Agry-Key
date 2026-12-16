import 'package:flutter/material.dart';
import '../widgets/voice_text_field.dart';
import '../services/orders_service.dart';
import 'payment_screen.dart';

class PlaceOrderScreen extends StatefulWidget {
  final dynamic productId;
  final String? productName;
  final double? pricePerKg;
  final double? price;
  final String? unit;
  final String? farmerName;
  final dynamic farmerId;

  const PlaceOrderScreen({
    super.key,
    this.productId,
    this.productName,
    this.pricePerKg,
    this.price,
    this.unit,
    this.farmerName,
    this.farmerId,
  });

  @override
  State<PlaceOrderScreen> createState() => _PlaceOrderScreenState();
}

class _PlaceOrderScreenState extends State<PlaceOrderScreen> {
  final TextEditingController quantityController = TextEditingController();
  final TextEditingController addressController = TextEditingController();
  final TextEditingController notesController = TextEditingController();

  late double pricePerKg;
  late String unit;
  double totalAmount = 0;
  bool _isPlacingOrder = false;
  String? _errorMessage;

  @override
  void initState() {
    super.initState();
    pricePerKg = widget.pricePerKg ?? widget.price ?? 0.0;
    unit = widget.unit ?? "Kg";
  }

  void calculateTotal() {
    double qty = double.tryParse(quantityController.text) ?? 0;
    setState(() {
      totalAmount = qty * pricePerKg;
    });
  }

  Future<void> _placeOrder() async {
    final productId = widget.productId is int
        ? widget.productId as int
        : int.tryParse('${widget.productId ?? ''}');
    final qty = double.tryParse(quantityController.text.trim());
    final address = addressController.text.trim();
    if (productId == null || productId <= 0 || pricePerKg <= 0) {
      setState(() => _errorMessage =
          'This listing has no verified price or product ID. Return to the marketplace and open an active listing.');
      return;
    }
    if (qty == null || !qty.isFinite || qty <= 0) {
      setState(() => _errorMessage = 'Enter a valid quantity.');
      return;
    }
    if (address.isEmpty) {
      setState(() => _errorMessage = 'Enter a delivery address.');
      return;
    }

    setState(() {
      _isPlacingOrder = true;
      _errorMessage = null;
    });
    try {
      final order = await OrdersService.createOrder(
        productId: productId,
        quantity: qty,
        deliveryAddress: address,
        notes: notesController.text,
      );
      if (!mounted) return;
      Navigator.pushReplacement(
        context,
        MaterialPageRoute(
          builder: (_) => PaymentScreen(
            orderId: order.id,
            totalAmount: order.totalAmount,
            productName: order.productName,
            quantity: order.quantity,
            unit: order.unit,
            deliveryAddress: order.deliveryAddress,
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _isPlacingOrder = false;
        _errorMessage = e.toString().replaceFirst('Exception: ', '');
      });
    }
  }

  @override
  void dispose() {
    quantityController.dispose();
    addressController.dispose();
    notesController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: Colors.green,
        foregroundColor: Colors.white,
        title: const Text("Place Order"),
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Card(
              elevation: 3,
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      "Product Details",
                      style: TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 15),
                    ListTile(
                      leading: const Icon(
                        Icons.grass,
                        color: Colors.green,
                      ),
                      title: Text(widget.productName ?? "Produce listing"),
                      subtitle: Text("Price: ₹$pricePerKg / $unit"),
                    ),
                    const Divider(),
                    Text(
                      "Seller: ${widget.farmerName ?? 'Name not provided'}",
                    ),
                    const SizedBox(height: 5),
                    Text(
                      "Price: ₹$pricePerKg / $unit",
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 20),
            Text(
              "Quantity ($unit)",
              style: TextStyle(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 8),
            TextField(
              controller: quantityController,
              keyboardType: TextInputType.number,
              onChanged: (value) {
                calculateTotal();
              },
              decoration: InputDecoration(
                prefixIcon: const Icon(Icons.scale),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(12),
                ),
              ),
            ),
            const SizedBox(height: 20),
            const Text(
              "Delivery Address",
              style: TextStyle(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 8),
            VoiceTextField(
              controller: addressController,
              hintText: "Enter delivery address",
            ),
            const SizedBox(height: 20),
            const Text(
              "Additional Notes",
              style: TextStyle(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 8),
            VoiceTextField(
              controller: notesController,
              hintText: "Any special instructions?",
            ),
            const SizedBox(height: 20),
            Card(
              color: Colors.green.shade50,
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Text(
                          "Price Per Kg",
                        ),
                        Text(
                          "₹${pricePerKg.toStringAsFixed(0)}",
                        ),
                      ],
                    ),
                    const SizedBox(height: 10),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Text(
                          "Total Amount",
                          style: TextStyle(
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                        Text(
                          "₹${totalAmount.toStringAsFixed(0)}",
                          style: const TextStyle(
                            color: Colors.green,
                            fontSize: 18,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
            if (_errorMessage != null) ...[
              const SizedBox(height: 12),
              Text(_errorMessage!, style: const TextStyle(color: Colors.red)),
            ],
            const SizedBox(height: 25),
            SizedBox(
              width: double.infinity,
              height: 55,
              child: ElevatedButton.icon(
                onPressed: _isPlacingOrder ? null : _placeOrder,
                icon: const Icon(
                  Icons.shopping_cart_checkout,
                ),
                label:
                    Text(_isPlacingOrder ? "Creating order…" : "Place Order"),
                style: ElevatedButton.styleFrom(
                  backgroundColor: Colors.green,
                  foregroundColor: Colors.white,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
