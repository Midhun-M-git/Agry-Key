import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import '../widgets/voice_text_field.dart';

class ChatFarmerScreen extends StatefulWidget {
  final String? farmerName;
  final String? farmerPhone;
  final String? productName;
  final String? farmerLocation;

  const ChatFarmerScreen({
    super.key,
    this.farmerName,
    this.farmerPhone,
    this.productName,
    this.farmerLocation,
  });

  @override
  State<ChatFarmerScreen> createState() => _ChatFarmerScreenState();
}

class _ChatFarmerScreenState extends State<ChatFarmerScreen> {
  final TextEditingController _messageController = TextEditingController();

  String get _name => widget.farmerName?.trim().isNotEmpty == true
      ? widget.farmerName!.trim()
      : 'Producer';
  String get _phone => widget.farmerPhone?.trim() ?? '';
  String get _product => widget.productName?.trim().isNotEmpty == true
      ? widget.productName!.trim()
      : 'Produce listing';
  String get _location => widget.farmerLocation?.trim().isNotEmpty == true
      ? widget.farmerLocation!.trim()
      : 'Location not provided';

  @override
  void dispose() {
    _messageController.dispose();
    super.dispose();
  }

  Future<void> _composeSms() async {
    final phone = _phone.replaceAll(RegExp(r'[^0-9+]'), '');
    final message = _messageController.text.trim();
    if (phone.isEmpty) {
      _showMessage('This listing has no seller phone number.');
      return;
    }
    if (message.isEmpty) {
      _showMessage('Write a message first.');
      return;
    }

    final uri = Uri(
      scheme: 'sms',
      path: phone,
      queryParameters: {'body': message},
    );
    try {
      if (await canLaunchUrl(uri)) {
        await launchUrl(uri, mode: LaunchMode.externalApplication);
        _messageController.clear();
        return;
      }
    } catch (_) {}
    _showMessage('No messaging app is available on this device.');
  }

  Future<void> _callFarmer() async {
    final phone = _phone.replaceAll(RegExp(r'[^0-9+]'), '');
    if (phone.isEmpty) {
      _showMessage('This listing has no seller phone number.');
      return;
    }
    final uri = Uri(scheme: 'tel', path: phone);
    try {
      if (await canLaunchUrl(uri)) {
        await launchUrl(uri, mode: LaunchMode.externalApplication);
        return;
      }
    } catch (_) {}
    _showMessage('Calling is not available on this device.');
  }

  void _showMessage(String value) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(value)));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF3F7F3),
      appBar: AppBar(
        title: Text(_name),
        backgroundColor: Colors.green.shade800,
        foregroundColor: Colors.white,
        actions: [
          IconButton(
            onPressed: _phone.isEmpty ? null : _callFarmer,
            tooltip: 'Call seller',
            icon: const Icon(Icons.call),
          ),
        ],
      ),
      body: Column(
        children: [
          Card(
            margin: const EdgeInsets.all(12),
            child: ListTile(
              leading: const Icon(Icons.inventory_2_outlined, color: Colors.green),
              title: Text(_product),
              subtitle: Text(_location),
            ),
          ),
          Expanded(
            child: Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Text(
                  _phone.isEmpty
                      ? 'The seller has not shared a phone number. Messaging is unavailable for this listing.'
                      : 'Your message will open in the phone’s SMS app. Review it there and tap Send. Agry-Key does not store this message.',
                  textAlign: TextAlign.center,
                ),
              ),
            ),
          ),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            color: Colors.white,
            child: SafeArea(
              child: Row(
                children: [
                  Expanded(
                    child: VoiceTextField(
                      controller: _messageController,
                      hintText: 'Write a message to the seller',
                    ),
                  ),
                  const SizedBox(width: 8),
                  CircleAvatar(
                    backgroundColor: Colors.green,
                    child: IconButton(
                      onPressed: _composeSms,
                      icon: const Icon(Icons.send, color: Colors.white, size: 20),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
