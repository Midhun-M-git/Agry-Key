import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import '../widgets/voice_text_field.dart';

/// Builds a quote message for the buyer to review and send using the device SMS app.
/// Quotes are not saved by Agry-Key until a server endpoint exists.
class RequestQuoteScreen extends StatefulWidget {
  final String? productName;
  final String? farmerName;
  final String? farmerPhone;
  final double? currentPrice;
  final String? unit;

  const RequestQuoteScreen({
    super.key,
    this.productName,
    this.farmerName,
    this.farmerPhone,
    this.currentPrice,
    this.unit,
  });

  @override
  State<RequestQuoteScreen> createState() => _RequestQuoteScreenState();
}

class _RequestQuoteScreenState extends State<RequestQuoteScreen> {
  final TextEditingController _quantityController = TextEditingController();
  final TextEditingController _offerController = TextEditingController();
  final TextEditingController _notesController = TextEditingController();

  String get _productName => widget.productName?.trim().isNotEmpty == true
      ? widget.productName!.trim()
      : 'Produce listing';
  String get _farmerName => widget.farmerName?.trim().isNotEmpty == true
      ? widget.farmerName!.trim()
      : 'Seller';
  String get _unit =>
      widget.unit?.trim().isNotEmpty == true ? widget.unit!.trim() : 'unit';
  String get _phone => widget.farmerPhone?.trim() ?? '';

  @override
  void dispose() {
    _quantityController.dispose();
    _offerController.dispose();
    _notesController.dispose();
    super.dispose();
  }

  Future<void> _submitQuote() async {
    final phone = _phone.replaceAll(RegExp(r'[^0-9+]'), '');
    final quantity = double.tryParse(_quantityController.text.trim());
    final offer = double.tryParse(_offerController.text.trim());
    if (phone.isEmpty) {
      return _showMessage('This listing has no seller phone number.');
    }
    if (quantity == null || !quantity.isFinite || quantity <= 0) {
      return _showMessage('Enter a valid quantity.');
    }
    if (offer == null || !offer.isFinite || offer <= 0) {
      return _showMessage('Enter your offer price per $_unit.');
    }

    final message = StringBuffer(
      'Hello $_farmerName, I would like to request a quote for '
      '${quantity.toString()} $_unit of $_productName at INR ${offer.toStringAsFixed(2)}/$_unit.',
    );
    final notes = _notesController.text.trim();
    if (notes.isNotEmpty) message.write(' Terms: $notes');
    final uri = Uri(
        scheme: 'sms',
        path: phone,
        queryParameters: {'body': message.toString()});
    try {
      if (await canLaunchUrl(uri)) {
        await launchUrl(uri, mode: LaunchMode.externalApplication);
        return;
      }
    } catch (_) {}
    _showMessage(
        'No SMS app is available on this device. Your quote was not sent.');
  }

  void _showMessage(String message) {
    if (mounted) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    }
  }

  @override
  Widget build(BuildContext context) {
    final price = widget.currentPrice;
    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: Colors.green,
        foregroundColor: Colors.white,
        title: const Text('Request a quote'),
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Card(
              child: ListTile(
                leading: const Icon(Icons.grass, color: Colors.green),
                title: Text(_productName),
                subtitle: Text(
                  '$_farmerName • Listed price: ${price == null ? 'not provided' : 'INR ${price.toStringAsFixed(2)}/$_unit'}',
                ),
              ),
            ),
            const SizedBox(height: 20),
            TextField(
              controller: _quantityController,
              keyboardType:
                  const TextInputType.numberWithOptions(decimal: true),
              decoration:
                  InputDecoration(labelText: 'Quantity', suffixText: _unit),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _offerController,
              keyboardType:
                  const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(
                  labelText: 'Your offer price',
                  prefixText: '₹ ',
                  suffixText: '/ $_unit'),
            ),
            const SizedBox(height: 12),
            VoiceTextField(
              controller: _notesController,
              hintText: 'Add delivery, quality, or timing terms (optional)',
            ),
            const SizedBox(height: 16),
            Text(
              _phone.isEmpty
                  ? 'The seller has not shared a phone number. A quote cannot be sent for this listing.'
                  : 'Review and send the quote in your SMS app. Agry-Key does not record that it was sent.',
              style: TextStyle(
                  color: _phone.isEmpty ? Colors.deepOrange : Colors.black54),
            ),
            const SizedBox(height: 24),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton.icon(
                onPressed: _phone.isEmpty ? null : _submitQuote,
                icon: const Icon(Icons.sms_outlined),
                label: const Text('Review quote in SMS'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
