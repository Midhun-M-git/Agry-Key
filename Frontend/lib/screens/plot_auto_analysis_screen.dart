import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:latlong2/latlong.dart';

import '../services/decision_service.dart';
import '../core/app_state.dart';

class PlotAutoAnalysisScreen extends ConsumerStatefulWidget {
  final double centroidLat;
  final double centroidLon;
  final double areaAcres;
  final double areaCents;
  final double areaHa;
  final List<LatLng> vertices;
  final String measurementMethod;
  final String measurementSource;

  const PlotAutoAnalysisScreen({
    super.key,
    required this.centroidLat,
    required this.centroidLon,
    required this.areaAcres,
    required this.areaCents,
    required this.areaHa,
    required this.vertices,
    required this.measurementMethod,
    required this.measurementSource,
  });

  @override
  ConsumerState<PlotAutoAnalysisScreen> createState() =>
      _PlotAutoAnalysisScreenState();
}

class _PlotAutoAnalysisScreenState
    extends ConsumerState<PlotAutoAnalysisScreen> {
  bool _loading = true;
  PlotAutoAnalyseResult? _result;
  String? _error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _runAnalysis());
  }

  Future<void> _runAnalysis() async {
    final district = AppState.district.isNotEmpty ? AppState.district : 'Unknown';
    final state = AppState.state.isNotEmpty ? AppState.state : 'Unknown';
    try {
      final result = await const DecisionService().autoAnalysePlot(
        centroidLat: widget.centroidLat,
        centroidLon: widget.centroidLon,
        areaAcres: widget.areaAcres,
        district: district,
        state: state,
      );
      if (!mounted) return;
      setState(() {
        _result = result;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
        _loading = false;
      });
    }
  }

  String _friendlyField(String field) {
    switch (field) {
      case 'soil_type':
        return 'Soil type';
      case 'water_source':
        return 'Water source';
      case 'top_crops':
        return 'Crop suitability';
      case 'weather_zone':
        return 'Weather zone';
      case 'market_prices':
        return 'Market prices';
      default:
        return field.replaceAll('_', ' ');
    }
  }

  @override
  Widget build(BuildContext context) {
    final district = AppState.district.isNotEmpty ? AppState.district : 'this region';
    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: Colors.green.shade800,
        foregroundColor: Colors.white,
        title: const Text(
          'Plot Analysis',
          style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold),
        ),
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // --- Area card ---
            Card(
              elevation: 4,
              shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(16)),
              child: Padding(
                padding: const EdgeInsets.all(20),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('Plot Area',
                        style: TextStyle(
                            fontSize: 14,
                            color: Colors.grey,
                            fontWeight: FontWeight.w500)),
                    const SizedBox(height: 8),
                    Text(
                      '${widget.areaAcres.toStringAsFixed(3)} acres',
                      style: const TextStyle(
                          fontSize: 32,
                          fontWeight: FontWeight.bold,
                          color: Colors.green),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      '${widget.areaCents.toStringAsFixed(2)} cents  •  ${widget.areaHa.toStringAsFixed(4)} ha',
                      style: const TextStyle(fontSize: 14, color: Colors.grey),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 20),
            // --- Analysis section ---
            if (_loading)
              const Center(
                child: Column(
                  children: [
                    SizedBox(height: 20),
                    CircularProgressIndicator(color: Colors.green),
                    SizedBox(height: 16),
                    Text('Analysing your plot...',
                        style: TextStyle(fontSize: 16, color: Colors.grey)),
                  ],
                ),
              )
            else if (_error != null && _result == null)
              Card(
                color: Colors.orange.shade50,
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Row(children: [
                        Icon(Icons.warning_amber, color: Colors.orange),
                        SizedBox(width: 8),
                        Text('Auto-analysis unavailable',
                            style: TextStyle(
                                fontWeight: FontWeight.bold, fontSize: 15)),
                      ]),
                      const SizedBox(height: 8),
                      const Text(
                          'Auto-analysis could not be completed. You can still save the plot.'),
                    ],
                  ),
                ),
              )
            else if (_result != null) ...[
              // Farm data card
              Card(
                elevation: 2,
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(16)),
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('Auto-detected Farm Data',
                          style: TextStyle(
                              fontSize: 15, fontWeight: FontWeight.bold)),
                      const Divider(),
                      _DataRow(
                          icon: Icons.terrain,
                          label: 'Soil Type',
                          value: _result!.soilType ?? 'Not detected'),
                      _DataRow(
                          icon: Icons.water_drop,
                          label: 'Water Source',
                          value: _result!.waterSource ?? 'Not detected'),
                      _DataRow(
                          icon: Icons.cloud,
                          label: 'Weather Zone',
                          value: _result!.weatherZone ?? 'Not detected'),
                      if (_result!.topCrops.isNotEmpty)
                        _DataRow(
                            icon: Icons.grass,
                            label: 'Suitable Crops',
                            value: _result!.topCrops.join(', ')),
                    ],
                  ),
                ),
              ),
              // Data gaps
              if (_result!.dataGaps.isNotEmpty) ...[
                const SizedBox(height: 20),
                const Text('Data Gaps',
                    style: TextStyle(
                        fontSize: 15,
                        fontWeight: FontWeight.bold,
                        color: Colors.deepOrange)),
                const SizedBox(height: 8),
                ..._result!.dataGaps.map((gap) => Card(
                      color: Colors.deepOrange.shade50,
                      margin: const EdgeInsets.only(bottom: 8),
                      child: Padding(
                        padding: const EdgeInsets.all(12),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Icon(Icons.info_outline,
                                color: Colors.deepOrange, size: 20),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                '${_friendlyField(gap.field)} data for $district is not yet available. We will update you when it is added.',
                                style: const TextStyle(fontSize: 13),
                              ),
                            ),
                          ],
                        ),
                      ),
                    )),
              ],
            ],
            const SizedBox(height: 32),
            // --- Confirm button ---
            SizedBox(
              width: double.infinity,
              height: 56,
              child: ElevatedButton.icon(
                onPressed: _loading ? null : () => Navigator.pop(context, true),
                icon: const Icon(Icons.check_circle_outline),
                label: const Text('Confirm & Save Plot',
                    style: TextStyle(fontSize: 16)),
                style: ElevatedButton.styleFrom(
                  backgroundColor: Colors.green,
                  foregroundColor: Colors.white,
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(12)),
                ),
              ),
            ),
            const SizedBox(height: 20),
          ],
        ),
      ),
    );
  }
}

class _DataRow extends StatelessWidget {
  final IconData icon;
  final String label;
  final String value;
  const _DataRow(
      {required this.icon, required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        children: [
          Icon(icon, size: 20, color: Colors.green.shade700),
          const SizedBox(width: 10),
          SizedBox(
              width: 110,
              child: Text(label,
                  style: const TextStyle(
                      fontWeight: FontWeight.w600, fontSize: 13))),
          Expanded(
              child: Text(value,
                  style: const TextStyle(fontSize: 13, color: Colors.black87))),
        ],
      ),
    );
  }
}
