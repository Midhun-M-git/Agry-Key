import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:url_launcher/url_launcher.dart';
import '../core/api_config.dart';
import '../core/app_state.dart';
import '../utils/localization.dart';
import '../utils/http_json.dart';

class EquipmentScreen extends StatefulWidget {
  const EquipmentScreen({super.key});

  @override
  State<EquipmentScreen> createState() => _EquipmentScreenState();
}

class _EquipmentScreenState extends State<EquipmentScreen> {
  List<Map<String, dynamic>> _equipmentList = [];
  bool _isLoading = true;
  String? _errorMessage;

  @override
  void initState() {
    super.initState();
    _fetchEquipment();
  }

  Future<void> _fetchEquipment() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      if (AppState.district.isEmpty) {
        setState(() {
          _isLoading = false;
          _errorMessage = L10n.get(
            "Please select your district to view farm machinery rental services.",
            "യന്ത്ര വാടക സേവനങ്ങൾ കാണാൻ ദയവായി നിങ്ങളുടെ ജില്ല തിരഞ്ഞെടുക്കുക.",
            "कृषि मशीनरी देखने के लिए कृपया अपना जिला चुनें।",
            "பண்ணை இயந்திரங்களைக் காண உங்கள் மாவட்டத்தைத் தேர்ந்தெடுக்கவும்.",
          );
        });
        return;
      }
      final district = AppState.district;
      final uri = Uri.parse(
          '${ApiConfig.baseUrl}/api/v1/services/equipment?district=${Uri.encodeComponent(district)}');

      final response = await http.get(uri).timeout(const Duration(seconds: 10));

      if (response.statusCode >= 200 && response.statusCode < 300) {
        final decoded = decodeJsonUtf8(response) as List<dynamic>;
        if (!mounted) return;
        setState(() {
          _equipmentList =
              decoded.map((e) => Map<String, dynamic>.from(e as Map)).toList();
          _isLoading = false;
        });
      } else {
        throw Exception("Failed to load equipment (${response.statusCode})");
      }
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _isLoading = false;
        _errorMessage =
            "Could not fetch equipment network. Check your connection.";
      });
    }
  }

  Future<void> _callOwner(String phone) async {
    final cleanPhone = phone.replaceAll(RegExp(r'[^0-9+]'), '');
    final uri = Uri.parse('tel:$cleanPhone');
    if (await canLaunchUrl(uri)) {
      await launchUrl(uri);
    }
  }

  Widget equipmentCard(Map<String, dynamic> item) {
    final name = item["name"] ?? "Equipment listing";
    final owner = item["owner"] ?? "Provider not named";
    final location = item["location"] ?? "Location not provided";
    final phone = item["phone"] as String?;
    final rate = item["rate_per_hour"] as num?;
    final unit = item["rate_unit"] ?? "unit";

    return Card(
      elevation: 2,
      margin: const EdgeInsets.only(bottom: 12),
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
                  radius: 24,
                  child: const Icon(Icons.agriculture,
                      color: Colors.green, size: 26),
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
                      const SizedBox(height: 2),
                      Text(
                        owner,
                        style: TextStyle(
                            color: Colors.grey.shade700, fontSize: 13),
                      ),
                      Text(
                        location,
                        style: const TextStyle(
                            color: Color(0xFF475569), fontSize: 12),
                      ),
                    ],
                  ),
                ),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Text(
                      rate == null
                          ? "Rate not provided"
                          : "INR ${rate.toStringAsFixed(2)}",
                      style: const TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.bold,
                        color: Colors.green,
                      ),
                    ),
                    Text(
                      "per $unit",
                      style:
                          TextStyle(color: Colors.grey.shade600, fontSize: 12),
                    ),
                  ],
                ),
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                if (item["is_smam_verified"] == true)
                  Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                    decoration: BoxDecoration(
                      color: Colors.blue.shade50,
                      borderRadius: BorderRadius.circular(6),
                    ),
                    child: Row(
                      children: [
                        const Icon(Icons.verified,
                            size: 12, color: Colors.blue),
                        const SizedBox(width: 4),
                        Text(
                          "SMAM listed",
                          style: TextStyle(
                              color: Colors.blue.shade900,
                              fontSize: 11,
                              fontWeight: FontWeight.w600),
                        ),
                      ],
                    ),
                  ),
                const Spacer(),
                ElevatedButton.icon(
                  onPressed: phone == null || phone.trim().isEmpty
                      ? null
                      : () => _callOwner(phone),
                  icon: const Icon(Icons.call, size: 16),
                  label: const Text("Book / Inquire"),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: Colors.green,
                    foregroundColor: Colors.white,
                    padding:
                        const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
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
        backgroundColor: Colors.green,
        foregroundColor: Colors.white,
        title: Text(
          L10n.get(
            "Equipment Rental (SMAM)",
            "കാർഷിക ഉപകരണങ്ങൾ",
            "कृषि उपकरण किराया",
            "வேளாண் உபகரணங்கள் வாடகை",
          ),
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: _fetchEquipment,
          ),
        ],
      ),
      body: _isLoading
          ? const Center(child: CircularProgressIndicator(color: Colors.green))
          : RefreshIndicator(
              onRefresh: _fetchEquipment,
              color: Colors.green,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  Container(
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: Colors.green.shade50,
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(color: Colors.green.shade200),
                    ),
                    child: Row(
                      children: [
                        const Icon(Icons.info_outline,
                            color: Colors.green, size: 22),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            "Equipment data is shown only when a verified provider listing is available.",
                            style: TextStyle(
                                color: Colors.green.shade900,
                                fontSize: 12,
                                height: 1.3),
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 14),
                  if (_equipmentList.isEmpty)
                    Center(
                      child: Padding(
                        padding: const EdgeInsets.all(24),
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(
                              _errorMessage ??
                                  "No verified equipment listings are available in this area.",
                              textAlign: TextAlign.center,
                              style: TextStyle(color: Colors.grey.shade600),
                            ),
                            if (_errorMessage != null) ...[
                              const SizedBox(height: 12),
                              OutlinedButton.icon(
                                onPressed: _fetchEquipment,
                                icon: const Icon(Icons.refresh),
                                label: const Text("Retry"),
                              ),
                            ],
                          ],
                        ),
                      ),
                    )
                  else
                    ..._equipmentList.map((e) => equipmentCard(e)),
                ],
              ),
            ),
    );
  }
}
