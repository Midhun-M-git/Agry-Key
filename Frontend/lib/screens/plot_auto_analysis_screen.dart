import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:latlong2/latlong.dart';

import '../services/decision_service.dart';
import '../core/app_state.dart';
import '../utils/localization.dart';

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
    final district =
        AppState.district.isNotEmpty ? AppState.district : 'Unknown';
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

  void _confirmAndContinue() {
    // This page was opened with Navigator.push. Pop it with a result so the
    // map and then the onboarding caller can unwind their own pushed routes.
    Navigator.of(context).pop(true);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: Colors.green.shade800,
        foregroundColor: Colors.white,
        title: Text(
          L10n.get('Plot Analysis', 'സ്ഥലത്തിന്റെ വിവരം'),
          style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold),
        ),
      ),
      bottomNavigationBar: SafeArea(
        top: false,
        child: Container(
          padding: const EdgeInsets.fromLTRB(20, 10, 20, 12),
          decoration: BoxDecoration(
            color: const Color(0xFFF5FAF5),
            boxShadow: [
              BoxShadow(
                color: Colors.black.withValues(alpha: 0.08),
                blurRadius: 10,
                offset: const Offset(0, -3),
              ),
            ],
          ),
          child: SizedBox(
            width: double.infinity,
            height: 56,
            child: ElevatedButton.icon(
              key: const Key('confirm_save_plot_analysis'),
              // The boundary is already saved before analysis starts. Let the
              // farmer continue even if an upstream data service is slow.
              onPressed: _confirmAndContinue,
              icon: const Icon(Icons.check_circle_outline),
              label: Text(
                _loading
                    ? L10n.get('Continue and save plot',
                        'തുടർന്ന് പ്ലോട്ട് സേവ് ചെയ്യുക')
                    : L10n.get('Confirm & Save Plot', 'ശരി, സേവ് ചെയ്യൂ'),
                style: const TextStyle(fontSize: 16),
              ),
              style: ElevatedButton.styleFrom(
                backgroundColor: Colors.green,
                foregroundColor: Colors.white,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                ),
              ),
            ),
          ),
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
                    Text(L10n.get('Plot Area', 'സ്ഥലത്തിന്റെ അളവ്'),
                        style: TextStyle(
                            fontSize: 14,
                            color: Colors.grey,
                            fontWeight: FontWeight.w500)),
                    const SizedBox(height: 8),
                    Text(
                      '${widget.areaAcres.toStringAsFixed(3)} ${L10n.get('acres', 'ഏക്കർ')}',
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
            const SizedBox(height: 24),
            // --- Analysis section ---
            if (_loading)
              Center(
                child: Column(
                  children: [
                    SizedBox(height: 20),
                    CircularProgressIndicator(color: Colors.green),
                    SizedBox(height: 16),
                    Text(
                        L10n.get('Analysing your plot...',
                            'നിങ്ങളുടെ സ്ഥലം പരിശോധിക്കുന്നു...'),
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
                      Row(children: [
                        Icon(Icons.warning_amber, color: Colors.orange),
                        SizedBox(width: 8),
                        Text(
                            L10n.get('Auto-analysis unavailable',
                                'സ്ഥലം പരിശോധിക്കാൻ കഴിഞ്ഞില്ല'),
                            style: TextStyle(
                                fontWeight: FontWeight.bold, fontSize: 15)),
                      ]),
                      const SizedBox(height: 8),
                      Text(L10n.get(
                          'Auto-analysis could not be completed. You can still save the plot.',
                          'സ്ഥലം പരിശോധിക്കാൻ കഴിഞ്ഞില്ല. എന്നാലും സ്ഥലം സേവ് ചെയ്യാം.')),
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
                      Text(
                          L10n.get('Auto-detected Farm Data',
                              'താനേ കിട്ടിയ കൃഷി വിവരം'),
                          style: TextStyle(
                              fontSize: 15, fontWeight: FontWeight.bold)),
                      const Divider(),
                      _DataRow(
                          icon: Icons.terrain,
                          label: L10n.get('Soil Type', 'മണ്ണ്'),
                          value: _result!.soilType ?? 'Not detected'),
                      if (_result!.soilSource == 'SOILGRIDS_SPATIAL_ESTIMATE')
                        const Text('ESTIMATED · 250 m grid · 0–5 cm. Soil data: ISRIC — World Soil Information, SoilGrids v2.0 (CC BY 4.0)'),
                      _DataRow(
                          icon: Icons.water_drop,
                          label: L10n.get('Water Source', 'വെള്ളം'),
                          value: _result!.waterSource ?? 'Not detected'),
                      if (_result!.waterSourceIsInferred)
                        const Padding(
                          padding: EdgeInsets.only(left: 30, top: 2, bottom: 6),
                          child: Text(
                              'Geographic/rainfall inference. Confirm the actual source on your farm.',
                              style: TextStyle(
                                  fontSize: 12, color: Colors.deepOrange)),
                        ),
                      _DataRow(
                          icon: Icons.cloud,
                          label: L10n.get('Weather Zone', 'കാലാവസ്ഥ'),
                          value: _result!.weatherZone ?? 'Not detected'),
                      if (_result!.annualRainfallMm != null)
                        _DataRow(
                            icon: Icons.water_drop,
                            label: L10n.get('Annual rain', 'വർഷമഴ'),
                            value:
                                '${_result!.annualRainfallMm!.toStringAsFixed(0)} mm/year · NASA POWER'),
                      if (_result!.meanAnnualTemperatureC != null)
                        _DataRow(
                            icon: Icons.thermostat,
                            label: L10n.get('Mean temperature', 'ശരാശരി ചൂട്'),
                            value:
                                '${_result!.meanAnnualTemperatureC!.toStringAsFixed(1)} °C/year'),
                      if (_result!.meanWinterTemperatureC != null)
                        _DataRow(
                            icon: Icons.ac_unit,
                            label: L10n.get('Winter mean', 'ശൈത്യകാല ചൂട്'),
                            value:
                                '${_result!.meanWinterTemperatureC!.toStringAsFixed(1)} °C'),
                      if (_result!.solarRadiationMjM2Day != null)
                        _DataRow(
                            icon: Icons.wb_sunny,
                            label: L10n.get('Solar radiation', 'സൂര്യപ്രകാശം'),
                            value:
                                '${_result!.solarRadiationMjM2Day!.toStringAsFixed(1)} MJ/m²/day'),
                      if (_result!.elevationM != null)
                        _DataRow(
                            icon: Icons.landscape,
                            label: L10n.get('Elevation', 'ഉയരം'),
                            value:
                                '${_result!.elevationM!.toStringAsFixed(0)} m · Open-Meteo'),
                      if (_result!.topCrops.isNotEmpty)
                        _DataRow(
                            icon: Icons.grass,
                            label: L10n.get('Suitable Crops', 'ചേരുന്ന വിളകൾ'),
                            value: _result!.topCrops.join(', ')),
                    ],
                  ),
                ),
              ),
              // Data gaps
              if (_result!.dataGaps.isNotEmpty) ...[
                const SizedBox(height: 20),
                Text(L10n.get('Data Gaps', 'കിട്ടാത്ത വിവരം'),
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
                                gap.reason,
                                style: const TextStyle(fontSize: 13),
                              ),
                            ),
                          ],
                        ),
                      ),
                    )),
              ],
            ],
            const SizedBox(height: 24),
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
