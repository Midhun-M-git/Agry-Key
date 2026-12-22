import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/app_state.dart';
import '../services/decision_service.dart';
import '../services/soil_service.dart';
import '../services/token_service.dart';
import '../services/tts_service.dart';
import '../utils/localization.dart';
import 'soil_report_form.dart';

class SoilHealthScreen extends ConsumerStatefulWidget {
  final int? initialPlotId;
  const SoilHealthScreen({super.key, this.initialPlotId});

  @override
  ConsumerState<SoilHealthScreen> createState() => _SoilHealthScreenState();
}

class _SoilHealthScreenState extends ConsumerState<SoilHealthScreen> {
  SoilHealthData? _data;
  bool _isLoading = true;
  String _selectedDistrict = '';
  Map<String, dynamic>? _resolved;
  int _request = 0;
  String? _soilIssue;
  int? _plotId;
  SoilReportItem? _lastSaved;

  final List<String> _districts = [
    "Palakkad",
    "Thrissur",
    "Kannur",
    "Malappuram",
    "Ernakulam",
    "Kozhikode",
    "Wayanad",
    "Coimbatore",
    "Madurai",
    "Salem",
    "Thanjavur",
    "Tirunelveli",
  ];

  bool _reading = false;

  Future<void> _listen() async {
    if (_reading) {
      await TTSService.stop();
      if (mounted) setState(() => _reading = false);
      return;
    }
    final soil = _resolved;
    final ml = L10n.get('en', 'ml') == 'ml';
    final message = soil?['status'] != 'AVAILABLE'
        ? L10n.get(
            'I couldn’t find the soil details for this field. You can ask the local farm office for help. No typing needed.',
            'ഈ സ്ഥലത്തെ മണ്ണിന്റെ വിവരം കിട്ടിയില്ല. കൃഷി ഭവനിൽ സഹായം ചോദിക്കാം. ഒന്നും ടൈപ്പ് ചെയ്യേണ്ട.')
        : switch (soil?['source_classification']) {
            'FARMER_LABORATORY' => L10n.get(
                'There is a soil test on file. Check the field and date with a helper.',
                'മണ്ണ് പരിശോധനാ ഫലം ഉണ്ട്. സഹായിയോടൊപ്പം സ്ഥലവും തീയതിയും ഉറപ്പാക്കുക.'),
            _ => L10n.get(
                'I found a soil estimate for the area. Your field may be different.',
                'ഈ പ്രദേശത്തെ മണ്ണിന്റെ ഏകദേശ വിവരം കിട്ടി. നിങ്ങളുടെ സ്ഥലത്ത് വ്യത്യാസം വരാം.'),
          };
    setState(() => _reading = true);
    if (TTSService.isMuted) TTSService.setMuted(false);
    await TTSService.speak(message, language: ml ? 'ml' : 'en');
    if (mounted) setState(() => _reading = false);
  }

  @override
  void dispose() {
    if (_reading) TTSService.stop();
    super.dispose();
  }

  @override
  void initState() {
    super.initState();
    _plotId = widget.initialPlotId;
    _loadInitialData();
  }

  Future<void> _loadInitialData() async {
    final session = await TokenService.loadSession();
    if (!mounted) return;
    if (ref.read(savedFarmProfileProvider).asData?.value == null &&
        session.role != 'BUYER') {
      try {
        await ref.read(savedFarmProfileProvider.notifier).refresh();
      } catch (_) {}
    }
    if (!mounted) return;
    _selectedDistrict = AppState.activeFarm.district;
    if (_selectedDistrict.isNotEmpty &&
        !_districts.contains(_selectedDistrict)) {
      _districts.add(_selectedDistrict);
    }
    await _fetchSoilData();
  }

  Future<void> _fetchSoilData() async {
    final request = ++_request;

    setState(() => _isLoading = true);
    final ownDistrict = _selectedDistrict == AppState.activeFarm.district;
    final profile = ref.read(savedFarmProfileProvider).asData?.value;
    final plots = profile?.plots;
    final plotId = plots?.any((p) => p.id == _plotId && _plotId != null) == true
        ? _plotId
        : profile?.primaryPlot?.id ??
            (plots?.length == 1 ? plots!.first.id : null);
    final ambiguous = (plots?.length ?? 0) > 1 && plotId == null;
    Map<String, dynamic>? resolved;
    String? issue;
    if (!ownDistrict) {
      issue = L10n.get('Select your farm district to see your soil results.',
          'മണ്ണിന്റെ വിവരങ്ങൾ കാണാൻ കൃഷിയിടമുള്ള ജില്ല തിരഞ്ഞെടുക്കുക.');
    } else if (ambiguous) {
      issue = L10n.get('Choose a saved plot to check its soil.',
          'മണ്ണിന്റെ വിവരങ്ങൾ കാണാൻ കൃഷിയിടം തിരഞ്ഞെടുക്കുക.');
    } else {
      try {
        resolved = await ref
            .read(decisionServiceProvider)
            .getResolvedSoilProvenance(plotId: plotId);
      } catch (_) {
        issue = L10n.get(
            'Could not reach your soil report. Check your connection and refresh.',
            'മണ്ണിന്റെ റിപ്പോർട്ട് ലഭിച്ചില്ല. ഇന്റർനെറ്റ് പരിശോധിച്ച് വീണ്ടും ശ്രമിക്കുക.');
      }
    }
    if (!mounted || request != _request) return;
    // Show the resolved plot immediately, independently of optional reports.
    setState(() {
      _resolved = resolved;
      _soilIssue = issue;
      _data = null;
      _isLoading = false;
    });
    final data = await SoilService.getSoilHealth(
      district: _selectedDistrict,
      soilType: resolved?['soil_texture']?.toString() ?? "UNKNOWN",
      farmerProfileId: ownDistrict
          ? profile?.farmerProfileId ?? AppState.farmerProfileId
          : null,
    );
    if (mounted && request == _request) {
      setState(() {
        _resolved = resolved;
        _soilIssue = issue;
        _data = data;
        _isLoading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final profile = ref.watch(savedFarmProfileProvider).asData?.value;
    final plots = profile?.plots.where((p) => (p.id ?? 0) > 0).toList() ?? [];
    final ownDistrict = _selectedDistrict == AppState.activeFarm.district;
    final saved = _lastSaved;
    final reports = [
      if (ownDistrict &&
          saved != null &&
          saved.farmerProfileId == profile?.farmerProfileId &&
          !(_data?.userReports.any((r) => r.id == saved.id) ?? false))
        saved,
      ...?_data?.userReports,
    ];

    return Scaffold(
      appBar: AppBar(
        backgroundColor: Colors.green,
        foregroundColor: Colors.white,
        title: Text(
          L10n.get(
            "Soil Health & Recommendations",
            "മണ്ണിന്റെ ആരോഗ്യം & നിർദ്ദേശങ്ങൾ",
            "मिट्टी का स्वास्थ्य एवं सिफारिशें",
            "மண் ஆரோக்கியம் மற்றும் பரிந்துரைகள்",
          ),
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: _fetchSoilData,
          ),
        ],
      ),
      body: _isLoading
          ? const Center(child: CircularProgressIndicator())
          : SingleChildScrollView(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // District Selector Row
                  Card(
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(12)),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 16, vertical: 8),
                      child: Row(
                        children: [
                          const Icon(Icons.location_on, color: Colors.green),
                          const SizedBox(width: 10),
                          Text(
                            L10n.get(
                                "District:", "ജില്ല:", "जिला:", "மாவட்டம்:"),
                            style: const TextStyle(fontWeight: FontWeight.bold),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: DropdownButtonHideUnderline(
                              child: DropdownButton<String>(
                                value: _selectedDistrict.isEmpty
                                    ? null
                                    : _selectedDistrict,
                                isExpanded: true,
                                items: _districts.map((d) {
                                  return DropdownMenuItem<String>(
                                    value: d,
                                    child: Text(d,
                                        style: const TextStyle(
                                            fontWeight: FontWeight.w600)),
                                  );
                                }).toList(),
                                onChanged: (val) {
                                  if (val != null && val != _selectedDistrict) {
                                    setState(() => _selectedDistrict = val);
                                    _fetchSoilData();
                                  }
                                },
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(height: 12),

                  if (ownDistrict)
                    FilledButton.icon(
                      onPressed: _isLoading ? null : _listen,
                      icon: Icon(_reading ? Icons.stop_circle : Icons.volume_up,
                          size: 32),
                      label: Text(_reading
                          ? L10n.get('Stop', 'നിർത്തുക')
                          : L10n.get('Hear about my soil',
                              'മണ്ണിനെക്കുറിച്ച് കേൾക്കാം')),
                    ),
                  if (ownDistrict &&
                      profile != null &&
                      profile.farmerProfileId > 0 &&
                      plots.isNotEmpty)
                    ExpansionTile(
                        leading: const Icon(Icons.support_agent),
                        title: Text(L10n.get('Optional help with a lab report',
                            'സഹായിയോടൊപ്പം റിപ്പോർട്ട് ചേർക്കാം')),
                        children: [
                          FilledButton.icon(
                            icon: const Icon(Icons.add),
                            label: Text(L10n.get(
                                'Add lab report', 'ലാബ് റിപ്പോർട്ട് ചേർക്കുക')),
                            onPressed: () async {
                              final result = await Navigator.of(context)
                                  .push<SoilReportItem>(MaterialPageRoute(
                                      builder: (_) => SoilReportForm(
                                            profileId: profile.farmerProfileId,
                                            plots: {
                                              for (final p in plots)
                                                p.id!:
                                                    '${p.plotName} (#${p.id})'
                                            },
                                            initialPlotId: _plotId ??
                                                (plots.length == 1
                                                    ? plots.first.id
                                                    : null),
                                            ml: L10n.get('en', 'ml') == 'ml',
                                          )));
                              if (!context.mounted || result == null) return;
                              _lastSaved = result;
                              _plotId = result.plotId;
                              ScaffoldMessenger.of(context).showSnackBar(SnackBar(
                                  content: Text(L10n.get('Soil report saved.',
                                      'മണ്ണ് പരിശോധനാ റിപ്പോർട്ട് സേവ് ചെയ്തു.'))));
                              await _fetchSoilData();
                            },
                          )
                        ]),
                  if (reports.isNotEmpty) ...[
                    Text(
                      L10n.get(
                        "Your Lab Soil Health Cards",
                        "നിങ്ങളുടെ ലാബ് മണ്ണ് കാർഡുകൾ",
                        "आपके लैब मृदा स्वास्थ्य कार्ड",
                        "உங்கள் மண் சுகாதார அட்டை",
                      ),
                      style: const TextStyle(
                          fontSize: 16, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 8),
                    ...reports.map(
                      (r) => Card(
                        elevation: 2,
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(12)),
                        child: Padding(
                          padding: const EdgeInsets.all(14),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Wrap(
                                spacing: 12,
                                runSpacing: 6,
                                children: [
                                  Text(
                                    r.shcNumber ??
                                        L10n.get("Soil report",
                                            "മണ്ണ് പരിശോധനാ റിപ്പോർട്ട്"),
                                    style: const TextStyle(
                                        fontWeight: FontWeight.bold,
                                        fontSize: 16,
                                        color: Colors.green),
                                  ),
                                  Chip(
                                    label: Text(
                                        r.plotName ??
                                            L10n.get("Plot unspecified",
                                                "കൃഷിയിടം നൽകിയിട്ടില്ല"),
                                        style: const TextStyle(fontSize: 12)),
                                    backgroundColor: Colors.green.shade50,
                                  ),
                                ],
                              ),
                              Text(
                                  "${L10n.get("Lab:", "ലാബ്:", "प्रयोगशाला:", "ஆய்வகம்:")} ${r.testingLabName}",
                                  style: TextStyle(
                                      fontSize: 12,
                                      color: Colors.grey.shade600)),
                              if (r.issueDate != null)
                                Text(
                                    '${L10n.get("Report date", "റിപ്പോർട്ട് തീയതി")} · ${r.issueDate!.split("T").first}'),
                              const Divider(height: 16),
                              Wrap(
                                spacing: 12,
                                runSpacing: 12,
                                children: [
                                  if (r.clayPercent != null)
                                    _metricColumn(L10n.get('Clay', 'കളിമണ്ണ്'),
                                        '${r.clayPercent}%', Colors.brown),
                                  _metricColumn(
                                      "pH",
                                      r.phLevel?.toString() ?? "Unknown",
                                      Colors.orange),
                                  _metricColumn(
                                      L10n.get("Organic carbon", "ജൈവ കാർബൺ"),
                                      r.organicCarbonPercent == null
                                          ? L10n.get(
                                              "Not listed", "നൽകിയിട്ടില്ല")
                                          : "${r.organicCarbonPercent}%",
                                      Colors.brown),
                                  _metricColumn(L10n.get("Nitrogen", "നൈട്രജൻ"),
                                      _status(r.nitrogenStatus), Colors.blue),
                                  _metricColumn(
                                      L10n.get("Phosphorus", "ഫോസ്ഫറസ്"),
                                      _status(r.phosphorusStatus),
                                      Colors.teal),
                                  _metricColumn(
                                      L10n.get("Potassium", "പൊട്ടാസ്യം"),
                                      _status(r.potassiumStatus),
                                      Colors.purple),
                                ],
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(height: 16),
                  ],

                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                                _selectedDistrict.isEmpty
                                    ? "Select a district"
                                    : _selectedDistrict,
                                style: Theme.of(context).textTheme.titleMedium),
                            if (_selectedDistrict ==
                                    AppState.activeFarm.district &&
                                plots.length > 1)
                              DropdownButton<int>(
                                  isExpanded: true,
                                  value: plots.any((p) => p.id == _plotId)
                                      ? _plotId
                                      : profile?.primaryPlot?.id,
                                  hint: Text(L10n.get('Select farm plot',
                                      'കൃഷിയിടം തിരഞ്ഞെടുക്കുക')),
                                  items: [
                                    for (final p in plots)
                                      DropdownMenuItem(
                                          value: p.id, child: Text(p.plotName))
                                  ],
                                  onChanged: (id) {
                                    _plotId = id;
                                    _fetchSoilData();
                                  }),
                            if (_resolved?['status'] != 'AVAILABLE')
                              Text(_soilIssue ??
                                  L10n.get(
                                      'No soil details found here. Ask the local farm office for help.',
                                      'മണ്ണിന്റെ വിവരം കിട്ടിയില്ല. കൃഷി ഭവനിൽ സഹായം ചോദിക്കാം.'))
                            else ...[
                              Text(_resolved?['source_classification'] ==
                                      'SOILGRIDS_SPATIAL_ESTIMATE'
                                  ? 'ESTIMATED - 250 m grid - 0 to 5 cm depth'
                                  : _resolved?['source']?.toString() ??
                                      'Source unavailable'),
                              const SizedBox(height: 12),
                              Wrap(spacing: 18, runSpacing: 12, children: [
                                _metricBox(
                                    'Soil texture',
                                    _resolved?['soil_texture']?.toString() ??
                                        'Unknown',
                                    Icons.landscape,
                                    Colors.brown),
                                _metricBox(
                                    'pH',
                                    _resolved?['ph_level']?.toString() ??
                                        'Unknown',
                                    Icons.science,
                                    Colors.orange),
                                _metricBox(
                                    'Organic C (%)',
                                    _resolved?['organic_carbon_percent']
                                            ?.toString() ??
                                        'Unknown',
                                    Icons.grass,
                                    Colors.green),
                              ]),
                              if (_resolved?['source_classification'] ==
                                  'SOILGRIDS_SPATIAL_ESTIMATE')
                                const Padding(
                                    padding: EdgeInsets.only(top: 12),
                                    child: Text(soilGridsCredit)),
                            ],
                          ]),
                    ),
                  ),
                  const SizedBox(height: 16),
                  // Agronomic Fertilizer Recommendations
                  Text(
                    L10n.get(
                      "Recommended Fertilizer & Soil Health Actions",
                      "വളം & മണ്ണ് പരിപാലന നിർദ്ദേശങ്ങൾ",
                      "उर्वरक एवं मृदा स्वास्थ्य सिफारिशें",
                      "உரம் மற்றும் மண் பராமரிப்பு ஆலோசனைகள்",
                    ),
                    style: const TextStyle(
                        fontSize: 16, fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 8),

                  ...(_data?.recommendations ?? []).map(
                    (rec) => Card(
                      margin: const EdgeInsets.only(bottom: 10),
                      elevation: 1.5,
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12)),
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              children: [
                                const Icon(Icons.check_circle_outline,
                                    color: Colors.green, size: 20),
                                const SizedBox(width: 8),
                                Expanded(
                                  child: Text(
                                    rec.inputName,
                                    style: const TextStyle(
                                        fontWeight: FontWeight.bold,
                                        fontSize: 15),
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 6),
                            Text(
                              rec.purpose,
                              style: TextStyle(
                                  color: Colors.grey.shade800, fontSize: 13),
                            ),
                            const SizedBox(height: 6),
                            Container(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 10, vertical: 6),
                              decoration: BoxDecoration(
                                color: Colors.amber.shade50,
                                borderRadius: BorderRadius.circular(8),
                                border:
                                    Border.all(color: Colors.amber.shade200),
                              ),
                              child: Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  const Icon(Icons.lightbulb_outline,
                                      size: 16, color: Colors.amber),
                                  const SizedBox(width: 6),
                                  Expanded(
                                    child: Text(
                                      rec.applicationGuidance,
                                      style: TextStyle(
                                          fontSize: 12,
                                          color: Colors.amber.shade900),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
    );
  }

  String _status(String value) => switch (value) {
        'LOW' => L10n.get('Low', 'കുറവ്'),
        'MEDIUM' => L10n.get('Medium', 'ഇടത്തരം'),
        'HIGH' => L10n.get('High', 'കൂടുതൽ'),
        _ => L10n.get('Not listed', 'നൽകിയിട്ടില്ല'),
      };

  Widget _metricColumn(String title, String value, Color color) {
    return Column(
      children: [
        Text(title,
            style: TextStyle(fontSize: 12, color: Colors.grey.shade600)),
        const SizedBox(height: 2),
        Text(
          value,
          style: TextStyle(
              fontSize: 15, fontWeight: FontWeight.bold, color: color),
        ),
      ],
    );
  }

  Widget _metricBox(String label, String value, IconData icon, Color color) {
    return Column(
      children: [
        CircleAvatar(
          backgroundColor: color.withValues(alpha: 0.1),
          child: Icon(icon, color: color, size: 20),
        ),
        const SizedBox(height: 6),
        Text(value,
            style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 14)),
        Text(label,
            style: TextStyle(fontSize: 11, color: Colors.grey.shade600)),
      ],
    );
  }
}
