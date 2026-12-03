import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/app_state.dart';
import '../l10n/app_localizations.dart';
import '../services/ai_service.dart';
import '../services/location_service.dart';
import '../services/tts_service.dart';
import '../widgets/error_widget.dart';
import '../widgets/loading_widget.dart';
import '../widgets/voice_companion_bar.dart';

class CropAdvisoryScreen extends ConsumerStatefulWidget {
  const CropAdvisoryScreen({super.key});

  @override
  ConsumerState<CropAdvisoryScreen> createState() => _CropAdvisoryScreenState();
}

class _CropAdvisoryScreenState extends ConsumerState<CropAdvisoryScreen> {
  bool _isLoading = true;
  String? _errorMessage;
  Map<String, dynamic>? _recommendations;
  double _selectedAcreage = 1.0;
  String _selectedSoilType = 'RED_LOAMY';
  String _selectedWaterSource = 'BOREWELL';
  String? _plotName;
  String _activeSpeakingCropId = '';
  bool _hasSpokenInitialSummary = false;
  final List<Map<String, dynamic>> _customCandidates = [];

  final List<Map<String, String>> _soilOptions = [
    {'value': 'RED_LOAMY', 'label': 'Red Loamy', 'label_ml': 'ചെമ്മണ്ണ്', 'label_hi': 'लाल दोमट', 'label_ta': 'செம்மண்'},
    {'value': 'BLACK_CLAY', 'label': 'Black Clay', 'label_ml': 'കരിമണ്ണ്', 'label_hi': 'काली मिट्टी', 'label_ta': 'கரிசல் மண்'},
    {'value': 'ALLUVIAL', 'label': 'Alluvial', 'label_ml': 'എക്കൽ മണ്ണ്', 'label_hi': 'जलोढ़ मिट्टी', 'label_ta': 'வண்டல் மண்'},
    {'value': 'LATERITE', 'label': 'Laterite', 'label_ml': 'വെട്ടുകല്ല് മണ്ണ്', 'label_hi': 'लेटराइट', 'label_ta': 'செம்புரை மண்'},
    {'value': 'SANDY_LOAM', 'label': 'Sandy Loam', 'label_ml': 'മണൽ മണ്ണ്', 'label_hi': 'बलुई दोमट', 'label_ta': 'மணல் பாங்கான மண்'},
  ];

  final List<Map<String, String>> _waterOptions = [
    {'value': 'BOREWELL', 'label': 'Borewell', 'label_ml': 'കുഴൽക്കിണർ', 'label_hi': 'बोरवेल', 'label_ta': 'ஆழ்துளை கிணறு'},
    {'value': 'CANAL', 'label': 'Canal', 'label_ml': 'കനാൽ ജലം', 'label_hi': 'नहर', 'label_ta': 'கால்வாய்'},
    {'value': 'OPEN_WELL', 'label': 'Open Well', 'label_ml': 'തുറന്ന കിണർ', 'label_hi': 'खुला कुआं', 'label_ta': 'திறந்த கிணறு'},
    {'value': 'DRIP', 'label': 'Drip Irrigation', 'label_ml': 'തുള്ളിനന', 'label_hi': 'ड्रिप सिंचाई', 'label_ta': 'சொட்டு நீர்'},
    {'value': 'RAINFED', 'label': 'Rainfed', 'label_ml': 'മഴാശ്രയം', 'label_hi': 'वर्षा आधारित', 'label_ta': 'മാനാവാരി'},
  ];

  @override
  void initState() {
    super.initState();
    _loadPlotDetails();
    _fetchRecommendations();
  }

  void _loadPlotDetails() {
    if (AppState.farmPayload.containsKey('plots')) {
      final plots = AppState.farmPayload['plots'] as List?;
      if (plots != null && plots.isNotEmpty) {
        final firstPlot = plots[0] as Map<String, dynamic>;
        final rawName = firstPlot['plot_name']?.toString().trim();
        _plotName = (rawName != null && rawName.isNotEmpty) ? rawName : null;
        _selectedAcreage = double.tryParse(firstPlot['acreage']?.toString() ?? '1.0') ?? 1.0;
        final rawSoil = firstPlot['soil_type']?.toString().toUpperCase().replaceAll(' ', '_') ?? 'RED_LOAMY';
        if (_soilOptions.any((s) => s['value'] == rawSoil)) {
          _selectedSoilType = rawSoil;
        }
        final rawWater = firstPlot['water_source']?.toString().toUpperCase().replaceAll(' ', '_') ?? 'BOREWELL';
        if (_waterOptions.any((w) => w['value'] == rawWater)) {
          _selectedWaterSource = rawWater;
        }
      }
    }
  }

  Future<void> _fetchRecommendations({List<Map<String, dynamic>>? candidates}) async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      if (AppState.userDistrict.isEmpty || AppState.userLatitude == 0.0) {
        await LocationService.resolveRealLocation();
      }

      if (AppState.userDistrict.isEmpty) {
        setState(() {
          _isLoading = false;
          _errorMessage = context.l10n.plannerDistrictSelectError;
        });
        return;
      }

      final state = AppState.userState;
      final district = AppState.userDistrict;
      final lat = AppState.userLatitude;
      final lng = AppState.userLongitude;

      final res = await AIService.getCropRecommendations(
        state: state,
        district: district,
        acreage: _selectedAcreage,
        soilType: _selectedSoilType,
        waterSource: _selectedWaterSource,
        latitude: lat,
        longitude: lng,
        cropCandidates: candidates ?? _customCandidates,
      );

      if (mounted) {
        setState(() {
          _recommendations = res;
          _isLoading = false;
        });

        if (!_hasSpokenInitialSummary) {
          _speakInitialSummary(res);
        }
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _errorMessage = e.toString();
          _isLoading = false;
        });
      }
    }
  }

  void _speakInitialSummary(Map<String, dynamic> res) {
    if (TTSService.isMuted) return;

    final isMl = context.l10n.isMalayalam;
    final strategies = res['strategies'] as Map<String, dynamic>?;
    final isUnavailable = res['status'] == 'unavailable' ||
        strategies == null ||
        strategies.isEmpty;

    if (isUnavailable) {
      final speech = isMl
          ? "വിള വരുമാന പ്ലാനർ വിവരങ്ങൾ നിലവിൽ ലഭ്യമല്ല. തത്സമയ വിവരങ്ങൾ അല്ലെങ്കിൽ കർഷക വിവരങ്ങൾ ആവശ്യമാണ്."
          : "Crop income planner data is currently unavailable. Live observations or farmer input required.";
      _hasSpokenInitialSummary = true;
      TTSService.speak(speech);
      return;
    }

    final bestStrategy = strategies['option_a_max_profit'] ??
        strategies['highest_net_profit'] ??
        strategies['option_b_low_risk'];
    if (bestStrategy == null) return;
    final crop = (bestStrategy['crop'] as Map<String, dynamic>?) ?? bestStrategy;

    final name = isMl
        ? (crop['name_ml'] ?? crop['name_en'] ?? crop['name'])
        : (crop['name_en'] ?? crop['name']);

    final netProfit = (crop['net_profit'] as num?)?.toInt() ?? 0;
    final days = crop['duration_days'] ?? 90;

    final speech = isMl
        ? "നമസ്കാരം! നിങ്ങളുടെ കൃഷിഭൂമി വിവരങ്ങളും വിപണി നിരക്കുകളും വിശകലനം ചെയ്തതിൽ, ഏറ്റവും ഉയർന്ന വരുമാനം നൽകുന്ന വിള $name ആണ്. $days ദിവസത്തിനുള്ളിൽ ഏകദേശം $netProfit രൂപ അറ്റാദായം പ്രതീക്ഷിക്കാം."
        : "Hello! Based on your registered plot details and mandi prices, your top recommended crop is $name, projected to earn an estimated net return of $netProfit rupees in $days days.";

    _hasSpokenInitialSummary = true;
    TTSService.speak(speech);
  }

  void _playSpokenStrategy(Map<String, dynamic> crop, String badge) {
    final cropId = crop['crop_id']?.toString() ?? '';
    if (_activeSpeakingCropId == cropId) {
      TTSService.stop();
      setState(() => _activeSpeakingCropId = '');
      return;
    }

    setState(() => _activeSpeakingCropId = cropId);

    final isMl = context.l10n.isMalayalam;
    final name = isMl
        ? (crop['name_ml'] ?? crop['name_en'] ?? crop['name'])
        : (crop['name_en'] ?? crop['name']);

    final netProfit = (crop['net_profit'] as num?)?.toInt() ?? 0;
    final days = crop['duration_days'] ?? 90;
    final harvestPrice = crop['harvest_price_per_quintal'] ?? 0;

    final speech = isMl
        ? "നിങ്ങൾക്കായി നിർദ്ദേശിക്കുന്ന വിള $name ആണ്. വിളവെടുപ്പ് കാലാവധി $days ദിവസമാണ്. പ്രതീക്ഷിക്കുന്ന വിപണി വില ക്വിന്റലിന് $harvestPrice രൂപയാണ്. വളവും ഗതാഗത ചെലവും കഴിഞ്ഞ് ഏകദേശം $netProfit രൂപ ലാഭം പ്രതീക്ഷിക്കാം."
        : "Recommended option is $name. Growth cycle is $days days. Forecasted harvest market price is $harvestPrice rupees per quintal. Estimated net profit after input and transportation costs is $netProfit rupees.";

    TTSService.speak(speech);
  }

  @override
  void dispose() {
    TTSService.stop();
    super.dispose();
  }

  Widget _buildPlotContextCard() {
    final l10n = context.l10n;
    final profile = _recommendations?['farmer_profile'] as Map<String, dynamic>?;
    final district = profile?['district'] ?? AppState.userDistrict;
    final state = profile?['state'] ?? AppState.userState;
    final soilPhObj = profile?['soil_ph'] as Map<String, dynamic>?;

    final locText = "$district, $state";
    final soilText = _selectedSoilType.replaceAll('_', ' ');
    final waterText = _selectedWaterSource.replaceAll('_', ' ');
    final acreageLabel = "$_selectedAcreage ${l10n.plannerAcres}";
    final plotDisplayText = _plotName ?? l10n.plannerNoPlotRecord;

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.green.shade200, width: 1.2),
        boxShadow: [
          BoxShadow(
            color: Colors.green.withOpacity(0.06),
            blurRadius: 14,
            offset: const Offset(0, 4),
          )
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(
                  color: Colors.green.shade100,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: const Icon(Icons.verified, color: Color(0xFF1B5E20), size: 22),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      l10n.plannerPlotHeader,
                      style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 14, color: Color(0xFF1B5E20)),
                    ),
                    Text(
                      plotDisplayText,
                      style: TextStyle(fontSize: 12, color: Colors.grey.shade700, fontWeight: FontWeight.w500),
                    ),
                  ],
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                decoration: BoxDecoration(
                  color: Colors.green.shade50,
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: Colors.green.shade300),
                ),
                child: Text(
                  l10n.plannerLiveGps,
                  style: TextStyle(
                    fontSize: 10,
                    fontWeight: FontWeight.bold,
                    color: Colors.green.shade900,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 14),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              _buildContextBadge(Icons.location_on, locText),
              _buildContextBadge(Icons.terrain, soilText),
              _buildContextBadge(Icons.water_drop, waterText),
              if (soilPhObj != null && soilPhObj['value'] != null)
                _buildContextBadge(Icons.science_outlined, "pH: ${soilPhObj['value']} (${soilPhObj['source_label']})"),
              _buildContextBadge(Icons.trending_up, l10n.plannerPriceForecastActive),
            ],
          ),
          const SizedBox(height: 16),
          const Divider(height: 1),
          const SizedBox(height: 12),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                l10n.plannerCultivationArea,
                style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: Colors.black87),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                decoration: BoxDecoration(
                  color: Colors.green.shade100,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  acreageLabel,
                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.bold, color: Color(0xFF1B5E20)),
                ),
              ),
            ],
          ),
          Slider(
            value: _selectedAcreage,
            min: 0.5,
            max: 10.0,
            divisions: 19,
            activeColor: Colors.green.shade700,
            inactiveColor: Colors.green.shade100,
            label: acreageLabel,
            onChanged: (val) {
              setState(() => _selectedAcreage = double.parse(val.toStringAsFixed(1)));
            },
            onChangeEnd: (_) {
              _fetchRecommendations();
            },
          ),
          Text(
            l10n.plannerSelectSoilType,
            style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: Colors.black87),
          ),
          const SizedBox(height: 6),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: _soilOptions.map((soil) {
                final isSelected = _selectedSoilType == soil['value'];
                final label = l10n.isMalayalam ? (soil['label_ml'] ?? soil['label']!) : soil['label']!;
                return Padding(
                  padding: const EdgeInsets.only(right: 6),
                  child: FilterChip(
                    label: Text(label),
                    labelStyle: TextStyle(
                      fontSize: 11,
                      fontWeight: isSelected ? FontWeight.bold : FontWeight.normal,
                      color: isSelected ? Colors.white : Colors.black87,
                    ),
                    selected: isSelected,
                    selectedColor: Colors.green.shade700,
                    backgroundColor: Colors.grey.shade100,
                    checkmarkColor: Colors.white,
                    onSelected: (val) {
                      if (val) {
                        setState(() => _selectedSoilType = soil['value']!);
                        _fetchRecommendations();
                      }
                    },
                  ),
                );
              }).toList(),
            ),
          ),
          const SizedBox(height: 10),
          Text(
            l10n.plannerWaterSource,
            style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: Colors.black87),
          ),
          const SizedBox(height: 6),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: _waterOptions.map((water) {
                final isSelected = _selectedWaterSource == water['value'];
                final label = l10n.isMalayalam ? (water['label_ml'] ?? water['label']!) : water['label']!;
                return Padding(
                  padding: const EdgeInsets.only(right: 6),
                  child: FilterChip(
                    label: Text(label),
                    labelStyle: TextStyle(
                      fontSize: 11,
                      fontWeight: isSelected ? FontWeight.bold : FontWeight.normal,
                      color: isSelected ? Colors.white : Colors.black87,
                    ),
                    selected: isSelected,
                    selectedColor: Colors.blue.shade700,
                    backgroundColor: Colors.grey.shade100,
                    checkmarkColor: Colors.white,
                    onSelected: (val) {
                      if (val) {
                        setState(() => _selectedWaterSource = water['value']!);
                        _fetchRecommendations();
                      }
                    },
                  ),
                );
              }).toList(),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildContextBadge(IconData icon, String text) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: const Color(0xFFF0F7F0),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: Colors.green.shade200),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 14, color: Colors.green.shade800),
          const SizedBox(width: 5),
          Text(text, style: TextStyle(fontSize: 11, color: Colors.green.shade900, fontWeight: FontWeight.w600)),
        ],
      ),
    );
  }

  List<Widget> _buildVerifiableMetricRows(Map<String, dynamic> crop, AppLocalizations l10n) {
    final metrics = crop['metrics'] as Map<String, dynamic>?;
    final rows = <Widget>[];

    void addRowIfVerifiable(String metricKey, String label, {bool isBold = false}) {
      if (metrics == null || !metrics.containsKey(metricKey)) return;
      final m = metrics[metricKey] as Map<String, dynamic>?;
      if (m == null) return;

      final val = m['value'];
      final unit = m['unit']?.toString() ?? '';
      final source = m['source_label']?.toString();
      final enteredByFarmer = m['entered_by_farmer'] == true;

      if (val == null) return;
      if (!enteredByFarmer && (source == null || source.isEmpty)) return;

      final provenance = enteredByFarmer ? 'Farmer Input' : source!;
      final displayVal = unit == '₹'
          ? '₹$val ($provenance)'
          : (unit == '₹/Quintal' ? '₹$val / Q ($provenance)' : '$val $unit ($provenance)');

      if (rows.isNotEmpty) {
        rows.add(const SizedBox(height: 6));
      }
      rows.add(_buildMetricRow(label, displayVal, isBold: isBold));
    }

    addRowIfVerifiable('expected_yield', l10n.plannerMetricExpectedYield);
    addRowIfVerifiable('harvest_price', l10n.plannerMetricHarvestPrice);
    addRowIfVerifiable('gross_revenue', l10n.plannerMetricGrossRevenue);
    addRowIfVerifiable('seed_cost', l10n.plannerMetricSeedCost);
    addRowIfVerifiable('fertilizer_cost', l10n.plannerMetricFertilizerCost);
    addRowIfVerifiable('labor_cost', l10n.plannerMetricLaborCost);
    addRowIfVerifiable('transport_cost', l10n.plannerMetricTransportCost);
    addRowIfVerifiable('total_investment', l10n.plannerMetricTotalInvestment, isBold: true);

    return rows;
  }

  Widget _buildStrategyCard(Map<String, dynamic> strategyData, Color accentColor, {bool isHero = false}) {
    final l10n = context.l10n;
    final badge = l10n.isMalayalam
        ? (strategyData['badge_ml'] ?? strategyData['badge'] ?? 'Recommended')
        : (strategyData['badge'] ?? 'Recommended');

    final crop = (strategyData['crop'] as Map<String, dynamic>?) ?? strategyData;
    final cropId = crop['crop_id']?.toString() ?? '';
    final isSpeaking = _activeSpeakingCropId == cropId;

    final cropName = l10n.isMalayalam
        ? "${crop['name_ml'] ?? crop['name']} (${crop['name_en'] ?? crop['name']})"
        : (crop['name_en'] ?? crop['name'] ?? 'Crop');

    final netProfit = (crop['net_profit'] as num?)?.toInt() ?? 0;
    final roi = crop['roi_percentage'] ?? 0;
    final days = crop['duration_days'] ?? 90;
    final why = crop['why_recommended'] ?? '';

    final daysLabel = "$days ${l10n.plannerDays}";
    final profitLabel = "₹$netProfit";
    final roiLabel = "$roi% ${l10n.plannerMetricRoi}";
    final listenActionLabel = isSpeaking ? l10n.plannerStop : l10n.plannerListen;

    final verifiableRows = _buildVerifiableMetricRows(crop, l10n);

    return Container(
      margin: const EdgeInsets.only(bottom: 20),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: isHero ? Colors.green.shade600 : accentColor.withOpacity(0.35), width: isHero ? 2.0 : 1.2),
        boxShadow: [
          BoxShadow(
            color: (isHero ? Colors.green : accentColor).withOpacity(0.12),
            blurRadius: 14,
            offset: const Offset(0, 4),
          )
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
            decoration: BoxDecoration(
              color: isHero ? Colors.green.shade800 : accentColor.withOpacity(0.12),
              borderRadius: const BorderRadius.only(
                topLeft: Radius.circular(16),
                topRight: Radius.circular(16),
              ),
            ),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Expanded(
                  child: Row(
                    children: [
                      if (isHero) ...[
                        const Icon(Icons.star, color: Colors.amber, size: 18),
                        const SizedBox(width: 6),
                      ],
                      Expanded(
                        child: Text(
                          badge.toString(),
                          style: TextStyle(
                            fontSize: 14,
                            fontWeight: FontWeight.bold,
                            color: isHero ? Colors.white : accentColor,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                  decoration: BoxDecoration(
                    color: Colors.white,
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Row(
                    children: [
                      const Icon(Icons.timer_outlined, size: 13, color: Colors.black87),
                      const SizedBox(width: 4),
                      Text(
                        daysLabel,
                        style: const TextStyle(fontSize: 11, fontWeight: FontWeight.bold, color: Colors.black87),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(
                      child: Text(
                        cropName.toString(),
                        style: const TextStyle(
                          fontSize: 19,
                          fontWeight: FontWeight.bold,
                          color: Color(0xFF1B5E20),
                        ),
                      ),
                    ),
                    ElevatedButton.icon(
                      style: ElevatedButton.styleFrom(
                        backgroundColor: isSpeaking ? Colors.red.shade600 : Colors.green.shade700,
                        foregroundColor: Colors.white,
                        elevation: 0,
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                      ),
                      icon: Icon(isSpeaking ? Icons.stop : Icons.volume_up, size: 16),
                      label: Text(
                        listenActionLabel,
                        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.bold),
                      ),
                      onPressed: () => _playSpokenStrategy(crop, badge.toString()),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: Colors.green.shade50,
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(color: Colors.green.shade300),
                  ),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            l10n.plannerProjectedNetProfit,
                            style: TextStyle(
                              fontSize: 10,
                              fontWeight: FontWeight.bold,
                              color: Colors.green.shade900,
                              letterSpacing: 0.5,
                            ),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            profitLabel,
                            style: TextStyle(
                              fontSize: 25,
                              fontWeight: FontWeight.bold,
                              color: Colors.green.shade900,
                            ),
                          ),
                        ],
                      ),
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                        decoration: BoxDecoration(
                          color: Colors.green.shade700,
                          borderRadius: BorderRadius.circular(8),
                        ),
                        child: Text(
                          roiLabel,
                          style: const TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.bold,
                            color: Colors.white,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                if (verifiableRows.isNotEmpty) ...[
                  const SizedBox(height: 14),
                  Container(
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: const Color(0xFFF9FBF9),
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(color: Colors.grey.shade300),
                    ),
                    child: Column(
                      children: [
                        ...verifiableRows,
                        const SizedBox(height: 8),
                        Text(
                          l10n.plannerScenarioDisclaimer,
                          style: TextStyle(fontSize: 10, fontStyle: FontStyle.italic, color: Colors.grey.shade600),
                        ),
                      ],
                    ),
                  ),
                ],
                if (why.toString().isNotEmpty) ...[
                  const SizedBox(height: 12),
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Icon(Icons.lightbulb_outline, size: 16, color: Colors.orange),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Text(
                          why.toString(),
                          style: TextStyle(
                            fontSize: 12,
                            color: Colors.grey.shade800,
                            height: 1.35,
                          ),
                        ),
                      ),
                    ],
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildUnavailableCard() {
    final l10n = context.l10n;
    final reasonText = _recommendations?['reason'] ?? l10n.plannerUnavailableReasonDefault;
    final disclaimerText = _recommendations?['disclaimer'] ?? l10n.plannerScenarioDisclaimer;

    return Container(
      margin: const EdgeInsets.only(top: 8, bottom: 20),
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.amber.shade300, width: 1.5),
        boxShadow: [
          BoxShadow(
            color: Colors.amber.withOpacity(0.08),
            blurRadius: 10,
            offset: const Offset(0, 3),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(
                  color: Colors.amber.shade50,
                  shape: BoxShape.circle,
                ),
                child: Icon(Icons.info_outline, color: Colors.amber.shade900, size: 24),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Text(
                  l10n.plannerUnavailableTitle,
                  style: TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.bold,
                    color: Colors.amber.shade900,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Text(
            reasonText,
            style: TextStyle(
              fontSize: 13,
              color: Colors.grey.shade800,
              height: 1.4,
            ),
          ),
          const SizedBox(height: 14),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
            decoration: BoxDecoration(
              color: Colors.grey.shade100,
              borderRadius: BorderRadius.circular(8),
            ),
            child: Text(
              disclaimerText,
              style: TextStyle(
                fontSize: 11,
                fontStyle: FontStyle.italic,
                color: Colors.grey.shade700,
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildMetricRow(String label, String value, {bool isBold = false}) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Text(
          label,
          style: TextStyle(
            fontSize: 12,
            color: isBold ? Colors.black87 : Colors.grey.shade800,
            fontWeight: isBold ? FontWeight.bold : FontWeight.w500,
          ),
        ),
        Text(
          value,
          style: TextStyle(
            fontSize: 12,
            color: isBold ? Colors.green.shade900 : Colors.black87,
            fontWeight: isBold ? FontWeight.bold : FontWeight.w600,
          ),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final l10n = context.l10n;
    final strategies = _recommendations?['strategies'] as Map<String, dynamic>?;

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: const Color(0xFF1B5E20),
        title: Text(
          l10n.cropPlannerTitle,
          style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold),
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh, color: Colors.white),
            tooltip: l10n.actionRefresh,
            onPressed: () {
              _hasSpokenInitialSummary = false;
              _fetchRecommendations();
            },
          ),
        ],
      ),
      body: _isLoading
          ? LoadingWidget(
              message: l10n.plannerLoadingMessage,
            )
          : _errorMessage != null && strategies == null
              ? AppErrorWidget(
                  message: _errorMessage!,
                  onRetry: _fetchRecommendations,
                )
              : RefreshIndicator(
                  onRefresh: () async {
                    _hasSpokenInitialSummary = false;
                    await _fetchRecommendations();
                  },
                  child: SingleChildScrollView(
                    physics: const AlwaysScrollableScrollPhysics(),
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        _buildPlotContextCard(),
                        const SizedBox(height: 20),
                        Text(
                          l10n.plannerRankedAlternativesTitle,
                          style: const TextStyle(
                            fontSize: 18,
                            fontWeight: FontWeight.bold,
                            color: Colors.black87,
                          ),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          l10n.plannerRankedAlternativesSubtitle,
                          style: TextStyle(fontSize: 12, color: Colors.grey.shade700),
                        ),
                        const SizedBox(height: 16),
                        if (_recommendations?['status'] == 'unavailable' ||
                            strategies == null ||
                            (strategies.isEmpty && (_recommendations?['all_ranked_crops'] as List?)?.isEmpty != false)) ...[
                          _buildUnavailableCard(),
                        ] else ...[
                          if (strategies.containsKey('option_a_max_profit'))
                            _buildStrategyCard(strategies['option_a_max_profit'], Colors.green.shade800, isHero: true),
                          if (strategies.containsKey('highest_net_profit'))
                            _buildStrategyCard(strategies['highest_net_profit'], Colors.green.shade800, isHero: true),
                          if (strategies.containsKey('option_b_low_risk'))
                            _buildStrategyCard(strategies['option_b_low_risk'], Colors.blue.shade800),
                          if (strategies.containsKey('option_c_quick_cash'))
                            _buildStrategyCard(strategies['option_c_quick_cash'], Colors.orange.shade800),
                        ],
                      ],
                    ),
                  ),
                ),
      bottomNavigationBar: SafeArea(
        child: VoiceCompanionBar(
          customHint: l10n.plannerVoiceHint,
        ),
      ),
    );
  }
}
