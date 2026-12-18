import '../widgets/crop_reason.dart';
import '../widgets/crop_options.dart';
import '../services/planting_cycle.dart';
import '../widgets/decision_evidence.dart';
import '../utils/date_time_utils.dart';
import '../utils/decision_evidence_utils.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../services/soil_service.dart';
import '../core/app_state.dart';
import '../l10n/app_localizations.dart';
import '../models/decision_plan.dart';
import '../models/farm.dart';
import '../services/api_service.dart';
import '../services/decision_service.dart';
import '../services/token_service.dart';
import '../services/tts_service.dart';
import '../widgets/decision_results_section.dart';
import '../widgets/error_widget.dart';
import '../widgets/loading_widget.dart';
import '../widgets/voice_companion_bar.dart';

class CropAdvisoryScreen extends ConsumerStatefulWidget {
  const CropAdvisoryScreen({super.key});

  @override
  ConsumerState<CropAdvisoryScreen> createState() => _CropAdvisoryScreenState();
}

class _CropAdvisoryScreenState extends ConsumerState<CropAdvisoryScreen> {
  static const List<String> _supportedCrops = [
    'paddy',
    'banana',
    'coconut',
    'groundnut',
    'vegetables',
    'tapioca',
    'ginger',
  ];

  static const List<String> _seasons = [
    'VIRIPPU',
    'MUNDAKAN',
    'PUNCHA',
    'KHARIF',
    'RABI',
    'SUMMER',
  ];

  static const Map<String, String> _costCategories = {
    'land_preparation': 'Land preparation',
    'seeds_and_seedlings': 'Seeds and seedlings',
    'sowing_and_planting': 'Sowing and planting',
    'organic_fertilizers': 'Organic fertilizers',
    'chemical_fertilizers': 'Chemical fertilizers',
    'irrigation_and_water': 'Irrigation and water',
    'labour': 'Labour',
    'pest_and_disease_management': 'Pest and disease management',
    'equipment_and_machinery': 'Equipment and machinery',
    'harvesting': 'Harvesting',
    'packaging': 'Packaging',
    'transportation': 'Transportation',
    'miscellaneous': 'Miscellaneous',
  };

  bool _isLoadingFarm = true;
  bool _isSubmittingPlan = false;
  bool _noSavedProfile = false;
  String? _farmLoadError;
  String? _formError;

  SavedFarmProfile? _savedFarm;
  DecisionPlanResponse? _decisionPlan;
  Map<String, dynamic>? _autoRecommendResult;

  bool _isAutoRecommending = false;
  String? _autoRecommendError;

  // Automatic recommendation finance constraints (separate from manual planner settings).
  bool _autoBudgetEnabled = false;
  final TextEditingController _autoBudgetController = TextEditingController();
  String _autoRiskPreference = 'BALANCED';

  // Farmer-entered cost evidence is kept in this screen only and sent with a plan request.
  // Empty amounts remain missing; only an explicit zero or not-applicable toggle is sent.
  final Map<String, TextEditingController> _farmerCostControllers = {};
  final Set<String> _farmerCostNotApplicable = {};

  // Farm area override / fallback when farmAreaComplete == false
  final TextEditingController _farmAreaController = TextEditingController();
  String _areaUnit = 'acres';

  // Seasonal & Crop selection
  String? _selectedSeason;
  final TextEditingController _plantingMonthController = TextEditingController();
  final TextEditingController _maxDurationController = TextEditingController();
  final Set<String> _selectedCrops = {};

  // Soil & Climate optional observations
  final TextEditingController _soilPhController = TextEditingController();
  final TextEditingController _organicCarbonController = TextEditingController();
  String? _selectedDrainage;
  bool _useRegionalSoilEstimate = false;
  final TextEditingController _tempController = TextEditingController();
  final TextEditingController _rainfallController = TextEditingController();
  final TextEditingController _humidityController = TextEditingController();

  // Water & Irrigation (tri-state: null = Unknown, true = Yes, false = No)
  bool? _irrigationAvailable;
  bool _waterBudgetEnforced = false;
  final TextEditingController _availableWaterController = TextEditingController();
  String _waterUnit = 'm3';
  String _waterAreaScope = 'unspecified';
  final TextEditingController _effectiveRainfallController = TextEditingController();

  // Optional Budget
  bool _enableBudget = false;
  final TextEditingController _budgetController = TextEditingController();
  String _budgetUnit = 'INR';
  String _budgetAreaScope = 'unspecified';

  // Optional Crop-Area Bound (single quick-add bound on selected crop)
  String? _boundCrop;
  final TextEditingController _boundMinController = TextEditingController();
  final TextEditingController _boundMaxController = TextEditingController();
  String _boundUnit = 'ha';
  bool _boundMustPlant = false;

  // Preferences
  String _riskPreference = 'BALANCED';
  bool _includeConditionalCrops = false;
  bool _allowScaleOfFinance = false;
  bool _allowValidatedForecast = false;
  bool _runSensitivity = true;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _loadSavedFarmProfile();
    });
  }

  @override
  void dispose() {
    _farmAreaController.dispose();
    _plantingMonthController.dispose();
    _maxDurationController.dispose();
    _soilPhController.dispose();
    _organicCarbonController.dispose();
    _tempController.dispose();
    _rainfallController.dispose();
    _humidityController.dispose();
    _availableWaterController.dispose();
    _effectiveRainfallController.dispose();
    _budgetController.dispose();
    _autoBudgetController.dispose();
    for (final controller in _farmerCostControllers.values) {
      controller.dispose();
    }
    _boundMinController.dispose();
    _boundMaxController.dispose();
    super.dispose();
  }

  Future<void> _loadSavedFarmProfile() async {
    if (!mounted) return;
    setState(() {
      _isLoadingFarm = true;
      _farmLoadError = null;
      _noSavedProfile = false;
    });

    try {
      final profile = await ref.read(savedFarmProfileProvider.notifier).refresh();
      if (!mounted) return;
      if (profile == null) {
        setState(() {
          _savedFarm = null;
          _noSavedProfile = true;
          _isLoadingFarm = false;
        });
        return;
      }

      if (profile.farmAreaComplete && profile.totalAcreage != null && profile.totalAcreage! > 0) {
        _farmAreaController.text = profile.totalAcreage!.toString();
        _areaUnit = 'acres';
      } else {
        _farmAreaController.clear();
      }

      setState(() {
        _savedFarm = profile;
        _noSavedProfile = !profile.hasLocation;
        _isLoadingFarm = false;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      if (e.isAuthenticationError) {
        await _handleSessionExpired();
        return;
      }
      if (e.isNotFound) {
        setState(() {
          _savedFarm = null;
          _noSavedProfile = true;
          _isLoadingFarm = false;
        });
        return;
      }
      setState(() {
        _isLoadingFarm = false;
        _farmLoadError = e.message;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _isLoadingFarm = false;
        _farmLoadError = 'Unable to load farm profile: $e';
      });
    }
  }

  Future<void> _handleSessionExpired() async {
    await TokenService.logout();
    ref.read(savedFarmProfileProvider.notifier).clear();
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Session expired. Please sign in again.'),
        backgroundColor: Colors.red,
      ),
    );
    context.go('/login');
  }

  double? _parseOptionalDouble(TextEditingController ctrl, String fieldName) {
    final text = ctrl.text.trim();
    if (text.isEmpty) return null;
    final val = double.tryParse(text);
    if (val == null || !val.isFinite) {
      throw FormatException('$fieldName must be a valid finite number.');
    }
    return val;
  }

  String _costInputKey(String crop, String category) => '$crop::$category';

  TextEditingController _farmerCostController(String crop, String category) {
    final key = _costInputKey(crop, category);
    return _farmerCostControllers.putIfAbsent(key, () => TextEditingController());
  }

  Map<String, List<FarmerCostItemInput>> _collectFarmerCostsByCrop({
    Set<String>? onlyCrops,
  }) {
    final result = <String, List<FarmerCostItemInput>>{};
    for (final crop in _supportedCrops) {
      if (onlyCrops != null && !onlyCrops.contains(crop)) continue;
      final items = <FarmerCostItemInput>[];
      for (final category in _costCategories.keys) {
        final key = _costInputKey(crop, category);
        if (_farmerCostNotApplicable.contains(key)) {
          items.add(FarmerCostItemInput(
            category: category,
            notApplicable: true,
          ));
          continue;
        }
        final raw = (_farmerCostControllers[key]?.text ?? '').trim();
        if (raw.isEmpty) continue;
        final amount = double.tryParse(raw);
        if (amount == null || !amount.isFinite || amount < 0 || amount > 100000000) {
          throw FormatException(
            '${_costCategories[category]} for ${crop.toUpperCase()} must be between ₹0 and ₹100,000,000 per acre.',
          );
        }
        items.add(FarmerCostItemInput(
          category: category,
          amount: amount,
          unit: 'INR/acre',
        ));
      }
      if (items.isNotEmpty) result[crop] = items;
    }
    return result;
  }

  int? _parseOptionalInt(TextEditingController ctrl, String fieldName) {
    final text = ctrl.text.trim();
    if (text.isEmpty) return null;
    final val = int.tryParse(text);
    if (val == null) {
      throw FormatException('$fieldName must be a whole number.');
    }
    return val;
  }

  Future<void> _submitDecisionPlan() async {
    if (_isSubmittingPlan || _savedFarm == null) return;

    setState(() {
      _formError = null;
    });

    final farm = _savedFarm!;
    final stateName = (farm.state ?? '').trim();
    final districtName = (farm.district ?? '').trim();
    if (stateName.isEmpty || districtName.isEmpty) {
      setState(() {
        _formError = 'Please complete your farm State and District in Onboarding first.';
      });
      return;
    }

    try {
      double? farmArea;
      String areaUnit = _areaUnit;
      if (farm.farmAreaComplete && farm.totalAcreage != null && farm.totalAcreage! > 0) {
        farmArea = farm.totalAcreage!;
        areaUnit = 'acres';
      } else {
        farmArea = _parseOptionalDouble(_farmAreaController, 'Farm Area');
        if (farmArea == null || farmArea <= 0) {
          setState(() {
            _formError =
                'Persisted farm area is incomplete. Please enter a positive Farm Area before generating a plan.';
          });
          return;
        }
      }

      final plantingMonth = _parseOptionalInt(_plantingMonthController, 'Planting month');
      if (plantingMonth != null && (plantingMonth < 1 || plantingMonth > 12)) {
        setState(() => _formError = 'Planting month must be between 1 and 12.');
        return;
      }
      final maxDuration = _parseOptionalInt(_maxDurationController, 'Max crop duration');
      if (maxDuration != null && (maxDuration <= 0 || maxDuration > 1825)) {
        setState(() => _formError = 'Max duration must be between 1 and 1825 days.');
        return;
      }

      final soilPh = _parseOptionalDouble(_soilPhController, 'Soil pH');
      if (soilPh != null && (soilPh < 0 || soilPh > 14)) {
        setState(() => _formError = 'Soil pH must be between 0 and 14.');
        return;
      }
      final organicCarbon = _parseOptionalDouble(_organicCarbonController, 'Organic Carbon %');
      if (organicCarbon != null && (organicCarbon < 0 || organicCarbon > 15)) {
        setState(() => _formError = 'Organic Carbon % must be between 0 and 15.');
        return;
      }

      final soilInput = SoilObservationInput(
        soilPh: soilPh,
        organicCarbonPct: organicCarbon,
        drainage: _selectedDrainage,
        useRegionalSoilEstimate: _useRegionalSoilEstimate,
      );

      final temp = _parseOptionalDouble(_tempController, 'Temperature (°C)');
      final rain = _parseOptionalDouble(_rainfallController, 'Rainfall (mm)');
      final hum = _parseOptionalDouble(_humidityController, 'Humidity (%)');
      final climateObs = ClimateObservationInput(
        scope: 'HISTORICAL_SEASONAL_NORMAL',
        temperatureC: temp,
        rainfallMm: rain,
        humidityPct: hum,
      );
      final climateInput = climateObs.hasAnyValue
          ? ClimatePlanInput(seasonalClimateNormal: climateObs)
          : null;

      final availWater = _parseOptionalDouble(_availableWaterController, 'Available Water');
      if (availWater != null && availWater < 0) {
        setState(() => _formError = 'Available water cannot be negative.');
        return;
      }
      final effRain = _parseOptionalDouble(_effectiveRainfallController, 'Effective Rainfall (mm)');
      if (effRain != null && effRain < 0) {
        setState(() => _formError = 'Effective rainfall cannot be negative.');
        return;
      }

      final isPerHaWater = _waterUnit == 'm3/ha' || _waterUnit == 'mm';
      if (availWater != null &&
          isPerHaWater &&
          _waterAreaScope != 'per_total_farm_ha' &&
          _waterAreaScope != 'per_cultivated_ha') {
        setState(() {
          _formError =
              'Please choose a water area scope (per_total_farm_ha or per_cultivated_ha) for $_waterUnit.';
        });
        return;
      }
      final resolvedWaterScope = availWater != null
          ? (isPerHaWater ? _waterAreaScope : 'total_farm')
          : 'unspecified';

      final waterInput = WaterPlanInput(
        irrigationAvailable: _irrigationAvailable,
        waterBudgetEnforced: _waterBudgetEnforced,
        availableWater: availWater,
        waterUnit: availWater != null ? _waterUnit : null,
        waterAreaScope: resolvedWaterScope,
        effectiveRainfallMm: effRain,
      );

      BudgetPlanInput? budgetInput;
      if (_enableBudget) {
        final availBudget = _parseOptionalDouble(_budgetController, 'Available Budget');
        if (availBudget != null && availBudget < 0) {
          setState(() => _formError = 'Budget cannot be negative.');
          return;
        }
        if (availBudget != null &&
            _budgetUnit == 'INR/ha' &&
            _budgetAreaScope != 'per_total_farm_ha' &&
            _budgetAreaScope != 'per_cultivated_ha') {
          setState(() {
            _formError =
                'Please choose a budget area scope (per_total_farm_ha or per_cultivated_ha) for INR/ha.';
          });
          return;
        }
        final resolvedBudgetScope = availBudget != null
            ? (_budgetUnit == 'INR/ha' ? _budgetAreaScope : 'total_farm')
            : 'unspecified';
        budgetInput = BudgetPlanInput(
          enforced: true,
          availableBudget: availBudget,
          budgetUnit: _budgetUnit,
          budgetAreaScope: resolvedBudgetScope,
        );
      }

      Map<String, CropAreaBoundInput>? cropBounds;
      if (_boundCrop != null) {
        final bMin = _parseOptionalDouble(_boundMinController, 'Min Crop Area');
        final bMax = _parseOptionalDouble(_boundMaxController, 'Max Crop Area');
        if (bMin != null && bMin < 0) {
          setState(() => _formError = 'Minimum crop area cannot be negative.');
          return;
        }
        if (bMax != null && bMax <= 0) {
          setState(() => _formError = 'Maximum crop area must be greater than zero.');
          return;
        }
        if (bMin != null && bMax != null && bMin > bMax) {
          setState(() => _formError = 'Crop minimum area cannot exceed maximum area.');
          return;
        }
        if (_selectedCrops.isNotEmpty && !_selectedCrops.contains(_boundCrop)) {
          setState(() {
            _formError = 'Crop-area bound target "$_boundCrop" must be in the selected crops.';
          });
          return;
        }
        cropBounds = {
          _boundCrop!: CropAreaBoundInput(
            minArea: bMin,
            maxArea: bMax,
            areaUnit: _boundUnit,
            mustPlant: _boundMustPlant,
          ),
        };
      }

      final req = DecisionPlanRequest(
        state: stateName,
        district: districtName,
        taluk: farm.subDistrict,
        season: _selectedSeason,
        plantingMonth: plantingMonth,
        maxDurationDays: maxDuration,
        farmArea: farmArea,
        areaUnit: areaUnit,
        crops: _selectedCrops.isNotEmpty ? _selectedCrops.toList() : null,
        soilInfo: soilInput.hasAnyValue ? soilInput : null,
        climate: climateInput,
        water: waterInput,
        budget: budgetInput,
        cropBounds: cropBounds,
        farmerCostsByCrop: _collectFarmerCostsByCrop(
          onlyCrops: _selectedCrops.isNotEmpty ? _selectedCrops : null,
        ),
        preferences: DecisionPreferences(
          riskPreference: _riskPreference,
          includeConditionalCrops: _includeConditionalCrops,
          allowScaleOfFinanceEstimates: _allowScaleOfFinance,
          allowValidatedForecast: _allowValidatedForecast,
          runSensitivity: _runSensitivity,
        ),
        observationDate: DateTime.now(),
      );

      setState(() => _isSubmittingPlan = true);

      final plan = await ref.read(decisionServiceProvider).createDecisionPlan(req);
      if (!mounted) return;

      setState(() {
        _decisionPlan = plan;
        _isSubmittingPlan = false;
      });
      _speakPlanSummary(plan);
    } on FormatException catch (e) {
      if (!mounted) return;
      setState(() {
        _isSubmittingPlan = false;
        _formError = e.message;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      if (e.isAuthenticationError) {
        setState(() => _isSubmittingPlan = false);
        await _handleSessionExpired();
        return;
      }
      setState(() {
        _isSubmittingPlan = false;
        _formError = e.message;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _isSubmittingPlan = false;
        _formError = 'Decision planning failed: $e';
      });
    }
  }

  void _speakPlanSummary(DecisionPlanResponse plan) {
    if (TTSService.isMuted) return;
    final top = plan.allocation.cropAllocations.isNotEmpty
        ? plan.allocation.cropAllocations.first
        : null;
    final msg = top != null
        ? 'Plan status ${plan.planStatus}. Top allocation: ${top.cropName} on ${top.allocatedAreaHa.toStringAsFixed(2)} hectares.'
        : 'Decision plan finished with status ${plan.planStatus}.';
    TTSService.speak(msg);
  }

  Future<void> _runAutoLocationRecommend({String? overrideGeoType}) async {
    if (!mounted) return;
    setState(() {
      _autoRecommendResult = null;
      _isAutoRecommending = true;
      _autoRecommendError = null;
    });

    try {
      final farm = _savedFarm;
      if (farm == null || !farm.hasLocation) {
        setState(() {
          _isAutoRecommending = false;
          _autoRecommendError = 'Confirm your farm location first.';
        });
        return;
      }
      final plot = farm.primaryPlot;
      final valid = SavedFarmProfile.validCoordinates(farm.latitude, farm.longitude);
      final autoBudget = _autoBudgetEnabled
          ? _parseOptionalDouble(_autoBudgetController, 'Auto-recommendation budget')
          : null;
      if (_autoBudgetEnabled && (autoBudget == null || autoBudget <= 0)) {
        throw const FormatException('Enter a positive total-farm budget in INR or turn the budget constraint off.');
      }
      final result = await ref.read(decisionServiceProvider).autoRecommendCrops(
        plotId: plot?.id,
        latitude: plot?.latitude ?? (valid ? farm.latitude : null),
        longitude: plot?.longitude ?? (valid ? farm.longitude : null),
        village: plot == null ? farm.village : null,
        subDistrict: plot == null ? farm.subDistrict : null,
        district: farm.district,
        state: farm.state,
        geoType: overrideGeoType,
        locationSource: plot?.measurementSource ?? 'SAVED_FARM_PROFILE',
        originalCrop: plot?.cropSowed == false
            ? null
            : plot?.currentCrop ?? (AppState.mainCrop.isNotEmpty ? AppState.mainCrop : null),
        season: _selectedSeason,
        farmArea: _parseOptionalDouble(_farmAreaController, 'Farm area'),
        areaUnit: _areaUnit,
        irrigationAvailable: _irrigationAvailable,
        budgetInr: autoBudget,
        riskPreference: _autoRiskPreference,
        farmerCostsByCrop: _collectFarmerCostsByCrop(),
      );
      if (!mounted) return;
      setState(() {
        _autoRecommendResult = result;
        _isAutoRecommending = false;
      });
    } on FormatException catch (e) {
      if (!mounted) return;
      setState(() {
        _isAutoRecommending = false;
        _autoRecommendError = e.message;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _isAutoRecommending = false;
        _autoRecommendError = 'Auto-recommendation failed: $e';
      });
    }
  }

  Future<void> _openOnboarding() async {
    final result = await context.push('/farmer-onboarding');
    if (mounted) {
      await _loadSavedFarmProfile();
      if (result == true && mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Saved farm context refreshed.')),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final l10n = context.l10n;

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: const Color(0xFF1B5E20),
        foregroundColor: Colors.white,
        title: Text(
          l10n.cropPlannerTitle,
          style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold),
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.edit_location_alt_outlined, color: Colors.white),
            tooltip: 'Edit Farm Profile',
            onPressed: _openOnboarding,
          ),
          IconButton(
            icon: const Icon(Icons.refresh, color: Colors.white),
            tooltip: l10n.actionRefresh,
            onPressed: _loadSavedFarmProfile,
          ),
        ],
      ),
      body: _isLoadingFarm
          ? LoadingWidget(message: l10n.plannerLoadingMessage)
          : _farmLoadError != null
              ? AppErrorWidget(
                  message: _farmLoadError!,
                  onRetry: _loadSavedFarmProfile,
                )
              : _noSavedProfile
                  ? _buildOnboardingPrompt()
                  : SingleChildScrollView(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          _buildSavedFarmContextCard(_savedFarm!),
                          const SizedBox(height: 16),
                          _buildAutoLocationCard(_savedFarm!),
                          const SizedBox(height: 12),
                          _buildDecisionInputCard(_savedFarm!),
                          const SizedBox(height: 16),
                          if (_isSubmittingPlan)
                            const Padding(
                              padding: EdgeInsets.symmetric(vertical: 20),
                              child: LoadingWidget(message: 'Running agronomic feasibility, MCDA ranking, and LP/MILP allocation...'),
                            )
                          else if (_decisionPlan != null)
                            DecisionResultsSection(plan: _decisionPlan!),
                        ],
                      ),
                    ),
      bottomNavigationBar: SafeArea(
        child: VoiceCompanionBar(
          customHint: l10n.plannerVoiceHint,
        ),
      ),
    );
  }

  String _formatReadableTimestamp(String raw) {
    final parsed = tryParseTimestamp(raw);
    if (parsed == null) return raw;
    final local = parsed.toLocal();
    String two(int n) => n.toString().padLeft(2, '0');
    return '${local.year}-${two(local.month)}-${two(local.day)} ${two(local.hour)}:${two(local.minute)}';
  }

  Widget _buildEvidenceChip({
    required IconData icon,
    required String label,
    required String value,
    required bool available,
  }) {
    final fg = available ? const Color(0xFF1B5E20) : const Color(0xFF9A5B00);
    final bg = available ? const Color(0xFFEAF7EE) : const Color(0xFFFFF6E5);
    final border = available ? const Color(0xFFC8E6C9) : const Color(0xFFFFE0B2);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: border),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 14, color: fg),
          const SizedBox(width: 5),
          Text(
            '$label: $value',
            style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700, color: fg),
          ),
        ],
      ),
    );
  }

  Widget _buildMetricTile({
    required IconData icon,
    required String label,
    required String value,
  }) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: const Color(0xFFE1ECE4)),
      ),
      child: Row(
        children: [
          Icon(icon, size: 15, color: const Color(0xFF2E7D32)),
          const SizedBox(width: 7),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  label,
                  style: TextStyle(fontSize: 10.5, color: Colors.grey.shade600),
                ),
                const SizedBox(height: 1),
                Text(
                  value,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontSize: 12.5,
                    fontWeight: FontWeight.w700,
                    color: Color(0xFF12251D),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  static String _missingEvidenceLabel(String key) {
    switch (key) {
      case 'price_forecast':
        return 'a validated price forecast';
      case 'yield_forecast':
        return 'an ML-validated yield model';
      case 'cost_coverage':
        return 'a complete cultivation cost breakdown';
      case 'verified_crop_match':
        return 'a verified crop match for this location';
      default:
        return key.replaceAll('_', ' ');
    }
  }

  Widget _buildFarmerCostInputs() {
    return ExpansionTile(
      tilePadding: EdgeInsets.zero,
      childrenPadding: const EdgeInsets.only(bottom: 8),
      title: const Text(
        'Farmer-entered cultivation costs (optional)',
        style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700),
      ),
      subtitle: const Text(
        'Shared by both planners. Blank means unknown; 0 means confirmed zero. Mark N/A only when the category truly does not apply.',
        style: TextStyle(fontSize: 11.5),
      ),
      children: [
        for (final crop in _supportedCrops)
          ExpansionTile(
            key: PageStorageKey<String>('farmer-cost-crop-$crop'),
            tilePadding: const EdgeInsets.symmetric(horizontal: 8),
            childrenPadding: const EdgeInsets.symmetric(horizontal: 8),
            title: Text(crop[0].toUpperCase() + crop.substring(1)),
            children: [
              for (final entry in _costCategories.entries)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 3),
                  child: Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _farmerCostController(crop, entry.key),
                          enabled: !_farmerCostNotApplicable.contains(
                            _costInputKey(crop, entry.key),
                          ),
                          keyboardType: const TextInputType.numberWithOptions(decimal: true),
                          decoration: InputDecoration(
                            labelText: entry.value,
                            helperText: 'INR per acre; leave blank if unknown',
                            border: const OutlineInputBorder(),
                            isDense: true,
                          ),
                        ),
                      ),
                      const SizedBox(width: 4),
                      Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Tooltip(
                            message: 'Mark ${entry.value.toLowerCase()} as not applicable',
                            child: Checkbox(
                              value: _farmerCostNotApplicable.contains(
                                _costInputKey(crop, entry.key),
                              ),
                              onChanged: (value) {
                                final key = _costInputKey(crop, entry.key);
                                setState(() {
                                  if (value == true) {
                                    _farmerCostNotApplicable.add(key);
                                    _farmerCostController(crop, entry.key).clear();
                                  } else {
                                    _farmerCostNotApplicable.remove(key);
                                  }
                                });
                              },
                            ),
                          ),
                          const Text('N/A', style: TextStyle(fontSize: 10)),
                        ],
                      ),
                    ],
                  ),
                ),
            ],
          ),
      ],
    );
  }

  Widget _buildAutoLocationCard(SavedFarmProfile farm) {
    final locText = [farm.district, farm.state].whereType<String>().join(', ');
    final current = _autoRecommendResult?['original_crop_id']?.toString() ??
        (farm.primaryPlot?.cropSowed == false ? null : farm.primaryPlot?.currentCrop);
    final alts = ((_autoRecommendResult?['recommended_alternatives'] as List?) ?? const [])
        .whereType<Map<String, dynamic>>()
        .where((item) => !sameCrop(current, '${item['crop_id']}', '${item['crop_name']}'));
    final staleWarnings = (_autoRecommendResult?['stale_warnings'] as List<dynamic>?) ?? const [];
    final dataStatus = _autoRecommendResult?['data_collection_status'] as Map<String, dynamic>?;
    final history = dataStatus?['district_yield_history'];
    final intensity = dataStatus?['district_cropping_intensity'];
    final lastUpdated = _autoRecommendResult?['last_updated_at']?.toString();
    final geoStatus = _autoRecommendResult?['geo_resolution_status']?.toString();
    final geoCandidates = (_autoRecommendResult?['geo_candidates'] as List<dynamic>?) ?? const [];
    // Surface the exact evidence gap so the empty state is actionable rather
    // than a generic "no crops matched" message.
    final missingEvidence = ((dataStatus?['missing_evidence'] as List<dynamic>?) ?? const [])
        .map((e) => e.toString())
        .toList();
    final missingLabels = missingEvidence.map(_missingEvidenceLabel).toList();
    final emptyRecommendationMessage = missingLabels.isEmpty
        ? 'No crop currently clears the evidence bar for an actionable recommendation. '
            'Add local mandi price history and a complete cultivation cost breakdown, then retry.'
        : 'No crop currently clears the evidence bar for an actionable recommendation. '
            'Missing: ${missingLabels.join(', ')}.';

    return Container(
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: const Color(0xFFD7E8DC)),
        boxShadow: [
          BoxShadow(
            color: const Color(0xFF1B5E20).withValues(alpha: 0.06),
            blurRadius: 14,
            offset: const Offset(0, 6),
          ),
        ],
      ),
      child: Material(
        type: MaterialType.transparency,
        borderRadius: BorderRadius.circular(20),
        clipBehavior: Clip.antiAlias,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Container(
                    width: 40,
                    height: 40,
                    decoration: BoxDecoration(
                      gradient: const LinearGradient(
                        colors: [Color(0xFF12251D), Color(0xFF1E4D36)],
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                    ),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: const Icon(Icons.my_location_rounded, color: Color(0xFFFFC107), size: 20),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'Automatic Location Profit Advisor',
                        style: TextStyle(
                          fontSize: 15.5,
                          fontWeight: FontWeight.w800,
                          color: Color(0xFF12251D),
                        ),
                      ),
                      const SizedBox(height: 2),
                      Row(
                        children: [
                          Icon(Icons.place_outlined, size: 13, color: Colors.grey.shade600),
                          const SizedBox(width: 4),
                          Expanded(
                            child: Text(
                              locText.isNotEmpty ? locText : 'Location not set',
                              style: TextStyle(fontSize: 12, color: Colors.grey.shade700),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 14),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Apply a total investment cap', style: TextStyle(fontSize: 13)),
              subtitle: const Text('Filters alternatives by total-farm investment in INR.', style: TextStyle(fontSize: 11)),
              value: _autoBudgetEnabled,
              onChanged: (value) => setState(() => _autoBudgetEnabled = value),
            ),
            if (_autoBudgetEnabled) ...[
              TextField(
                controller: _autoBudgetController,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(
                  labelText: 'Total farm budget (INR)',
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 10),
            ],
            DropdownButtonFormField<String>(
              initialValue: _autoRiskPreference,
              decoration: const InputDecoration(
                labelText: 'Automatic recommendation risk preference',
                border: OutlineInputBorder(),
              ),
              items: const [
                DropdownMenuItem(value: 'CONSERVATIVE', child: Text('CONSERVATIVE')),
                DropdownMenuItem(value: 'BALANCED', child: Text('BALANCED')),
                DropdownMenuItem(value: 'AGGRESSIVE', child: Text('AGGRESSIVE')),
              ],
              onChanged: (value) => setState(() => _autoRiskPreference = value ?? 'BALANCED'),
            ),
            _buildFarmerCostInputs(),
            const SizedBox(height: 14),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton.icon(
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFF1B5E20),
                  foregroundColor: Colors.white,
                  minimumSize: const Size(double.infinity, 48),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
                  elevation: 0,
                ),
                onPressed: _isAutoRecommending ? null : _runAutoLocationRecommend,
                icon: _isAutoRecommending
                    ? const SizedBox.square(
                        dimension: 18,
                        child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                      )
                    : const Icon(Icons.auto_graph_rounded, size: 19),
                label: Text(
                  _isAutoRecommending ? 'Analyzing Location & Profits...' : 'Recommend crops for this farm',
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
              ),
            ),
            if (_autoRecommendError != null) ...[
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: const Color(0xFFFFF1F0),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: const Color(0xFFFFCCC7)),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.error_outline_rounded, size: 18, color: Color(0xFFC62828)),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        _autoRecommendError!,
                        style: const TextStyle(color: Color(0xFFC62828), fontSize: 12.5),
                      ),
                    ),
                  ],
                ),
              ),
            ],
            if (_autoRecommendResult != null &&
                _autoRecommendResult!['original_crop_id'] != null) ...[
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                decoration: BoxDecoration(
                  color: const Color(0xFFF7FAF7),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: const Color(0xFFE0EDE4)),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.compare_arrows_rounded, size: 17, color: Color(0xFF1B5E20)),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        'Current crop: ${_autoRecommendResult!['original_crop_id']}'
                        '${_autoRecommendResult!['original_crop_net_profit_inr'] != null ? ' (Est. Net Profit: ₹${_autoRecommendResult!['original_crop_net_profit_inr']})' : ''}',
                        style: const TextStyle(
                          fontSize: 12.5,
                          fontWeight: FontWeight.w700,
                          color: Color(0xFF12251D),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],
            if (geoStatus == 'AMBIGUOUS' && geoCandidates.isNotEmpty) ...[
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: const Color(0xFFFFF6EB),
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: const Color(0xFFFFCC80)),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Row(
                      children: [
                        Icon(Icons.alt_route_rounded, size: 18, color: Color(0xFFE65100)),
                        SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            'Multiple administrative localities match this name. Please select your exact locality:',
                            style: TextStyle(
                              fontSize: 12.5,
                              fontWeight: FontWeight.w700,
                              color: Color(0xFFBF360C),
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      runSpacing: 6,
                      children: [
                        for (final rawCand in geoCandidates)
                          ActionChip(
                            backgroundColor: Colors.white,
                            side: const BorderSide(color: Color(0xFFFFB74D)),
                            avatar: const Icon(Icons.location_city_rounded, size: 15, color: Color(0xFFE65100)),
                            label: Text('${(rawCand as Map<String, dynamic>)['official_name']} (${rawCand['geo_type']})'),
                            labelStyle: const TextStyle(
                              color: Color(0xFF12251D),
                              fontWeight: FontWeight.w600,
                            ),
                            onPressed: _isAutoRecommending
                                ? null
                                : () => _runAutoLocationRecommend(
                                      overrideGeoType: rawCand['geo_type']?.toString(),
                                    ),
                          ),
                      ],
                    ),
                  ],
                ),
              ),
            ],
            for (final raw in alts.take(3))
              Builder(builder: (_) {
                final item = raw;
                final verified = isVerifiedFinancialScenario(item);
                final diff = verified ? item['profit_difference_vs_original_inr'] : null;
                final risks = (item['main_risks'] as List<dynamic>?) ?? const [];
                final suitability = '${item['suitability_status'] ?? 'UNKNOWN'}';
                final isSuitable = const {'SUITABLE', 'FEASIBLE'}.contains(suitability.toUpperCase());
                return Container(
                  margin: const EdgeInsets.only(top: 12),
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: const Color(0xFFF5FAF6),
                    borderRadius: BorderRadius.circular(16),
                    border: Border.all(color: const Color(0xFFCFE4D5)),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              '${item['crop_name']}',
                              style: const TextStyle(
                                fontWeight: FontWeight.w800,
                                fontSize: 15.5,
                                color: Color(0xFF12251D),
                              ),
                            ),
                          ),
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                            decoration: BoxDecoration(
                              color: isSuitable ? const Color(0xFFE0F2E4) : const Color(0xFFFFF3E0),
                              borderRadius: BorderRadius.circular(10),
                            ),
                            child: Text(
                              suitability,
                              style: TextStyle(
                                fontSize: 10.5,
                                fontWeight: FontWeight.w800,
                                color: isSuitable ? const Color(0xFF1B5E20) : const Color(0xFFB26A00),
                              ),
                            ),
                          ),
                        ],
                      ),
                      if (verified)
                        DecisionEvidence(
                          price: item,
                          malayalam: Localizations.localeOf(context).languageCode == 'ml',
                        ),
                      const SizedBox(height: 10),
                      Container(
                        width: double.infinity,
                        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                        decoration: BoxDecoration(
                          gradient: const LinearGradient(
                            colors: [Color(0xFF142B20), Color(0xFF1D4633)],
                            begin: Alignment.topLeft,
                            end: Alignment.bottomRight,
                          ),
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: Row(
                          children: [
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  const Text(
                                    'Est. Net Profit',
                                    style: TextStyle(fontSize: 11, color: Color(0xFFBCE6D1)),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    verified
                                        ? '₹${item['expected_net_profit_inr']}'
                                        : 'N/A',
                                    style: const TextStyle(
                                      fontSize: 18,
                                      fontWeight: FontWeight.w800,
                                      color: Colors.white,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            Column(
                              crossAxisAlignment: CrossAxisAlignment.end,
                              children: [
                                Container(
                                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                                  decoration: BoxDecoration(
                                    color: Colors.white.withValues(alpha: 0.14),
                                    borderRadius: BorderRadius.circular(8),
                                  ),
                                  child: Text(
                                    'Confidence: ${item['confidence_level']}',
                                    style: const TextStyle(
                                      fontSize: 10.5,
                                      fontWeight: FontWeight.w700,
                                      color: Color(0xFFFFE082),
                                    ),
                                  ),
                                ),
                                if (diff != null) ...[
                                  const SizedBox(height: 4),
                                  Text(
                                    'vs current: ₹$diff',
                                    style: const TextStyle(fontSize: 11, color: Color(0xFFD8EFE4)),
                                  ),
                                ],
                              ],
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 10),
                      Row(
                        children: [
                          Expanded(
                            child: _buildMetricTile(
                              icon: Icons.payments_outlined,
                              label: 'Cost',
                              value: item['total_cultivation_cost_inr'] != null
                                  ? '₹${item['total_cultivation_cost_inr']}'
                                  : 'N/A',
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: _buildMetricTile(
                              icon: Icons.account_balance_wallet_outlined,
                              label: 'Investment',
                              value: item['investment_requirement_inr'] != null
                                  ? '₹${item['investment_requirement_inr']}'
                                  : 'N/A',
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 8),
                      Row(
                        children: [
                          Expanded(
                            child: _buildMetricTile(
                              icon: Icons.grass_rounded,
                              label: 'Expected Yield',
                              value: '${item['expected_yield_t_ha'] ?? 'N/A'} t/ha',
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: _buildMetricTile(
                              icon: Icons.storefront_rounded,
                              label: 'Market Price',
                              value: item['expected_price_inr_per_tonne'] != null
                                  ? '₹${item['expected_price_inr_per_tonne']}/t'
                                  : 'N/A',
                            ),
                          ),
                        ],
                      ),
                      if (item['crop_duration_days'] != null) ...[
                        const SizedBox(height: 8),
                        _buildEvidenceChip(
                          icon: Icons.schedule_rounded,
                          label: 'Duration',
                          value: '${item['crop_duration_days']} days',
                          available: true,
                        ),
                      ],
                      if (risks.isNotEmpty) ...[
                        const SizedBox(height: 8),
                        Container(
                          width: double.infinity,
                          padding: const EdgeInsets.all(9),
                          decoration: BoxDecoration(
                            color: const Color(0xFFFFF4ED),
                            borderRadius: BorderRadius.circular(10),
                            border: Border.all(color: const Color(0xFFFFD8BF)),
                          ),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Icon(Icons.shield_outlined, size: 15, color: Color(0xFFC84B00)),
                              const SizedBox(width: 6),
                              Expanded(
                                child: Text(
                                  'Risks: ${risks.join("; ")}',
                                  style: const TextStyle(fontSize: 11.5, color: Color(0xFF9A3800)),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ],
                      if (verified)
                        CropReason(
                          key: ObjectKey(item),
                          name: item['crop_name'].toString(),
                          id: item['crop_id'].toString(),
                          item: item,
                          status: dataStatus ?? const {},
                          best: identical(item, alts.first),
                          ml: Localizations.localeOf(context).languageCode == 'ml',
                        )
                      else if (item['explanation'] != null) ...[
                        const SizedBox(height: 8),
                        Text(
                          '${item['explanation']}',
                          style: TextStyle(fontSize: 12, color: Colors.grey.shade800, height: 1.35),
                        ),
                      ],
                    ],
                  ),
                );
              }),
            if (_autoRecommendResult != null && geoStatus != 'AMBIGUOUS' && alts.isEmpty) ...[
              if (dataStatus != null)
                CropOptions(status: {
                        ...dataStatus,
                        'plot_district': farm.district,
                        'plot_state': farm.state,
                        'plot_id': farm.primaryPlot?.id,
                        'plot_soil': farm.primaryPlot?.soilType,
                        'irrigation': _irrigationAvailable,
                        'recommendation_status':
                            _autoRecommendResult?['recommendation_status'],
                        'crop_financial_gate_results': _autoRecommendResult?[
                            'crop_financial_gate_results'],
                        if (_autoBudgetEnabled)
                          'budget': double.tryParse(_autoBudgetController.text)
                      },
                      current: current,
                    ml: Localizations.localeOf(context).languageCode == 'ml'),
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: const Color(0xFFF6F8F6),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: const Color(0xFFE0E6E1)),
                ),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(Icons.info_outline_rounded, size: 17, color: Colors.grey.shade700),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        emptyRecommendationMessage,
                        style: const TextStyle(fontSize: 12.5, color: Colors.black87, height: 1.35),
                      ),
                    ),
                  ],
                ),
              ),
            ],
            if (_autoRecommendResult != null) ...[
              DecisionEvidence(
                status: {
                  if (dataStatus != null) ...dataStatus,
                  'crop_financial_gate_results':
                      _autoRecommendResult?['crop_financial_gate_results'] ?? const [],
                },
                malayalam: Localizations.localeOf(context).languageCode == 'ml',
              ),
              const SizedBox(height: 8),
              Text(
                'Note: Estimated profits and yields are scenario-based projections, not guaranteed returns.',
                style: TextStyle(fontSize: 11, fontStyle: FontStyle.italic, color: Colors.grey.shade600),
              ),
              if ((history is Map && history.isNotEmpty) ||
                  (intensity is Map && intensity['value'] is num && intensity['unit'] == '%') ||
                  staleWarnings.isNotEmpty ||
                  lastUpdated != null ||
                  dataStatus?['soil']?['source_classification'] == 'SOILGRIDS_SPATIAL_ESTIMATE' ||
                  dataStatus?['soil']?['provenance'] == 'SOILGRIDS_SPATIAL_ESTIMATE' ||
                  dataStatus?['telemetry']?['soilgrids']?['ph_level'] != null)
                Theme(
                  data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
                  child: ExpansionTile(
                    tilePadding: EdgeInsets.zero,
                    childrenPadding: const EdgeInsets.only(bottom: 4),
                    title: Text(
                      'Sources & calculation details',
                      style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: Colors.grey.shade700),
                    ),
                    children: [
                      if (lastUpdated != null)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: Align(
                            alignment: Alignment.centerLeft,
                            child: Text(
                              'Last updated: ${_formatReadableTimestamp(lastUpdated)}',
                              style: TextStyle(fontSize: 11.5, color: Colors.grey.shade700),
                            ),
                          ),
                        ),
                      if (dataStatus?['soil']?['source_classification'] == 'SOILGRIDS_SPATIAL_ESTIMATE' ||
                          dataStatus?['soil']?['provenance'] == 'SOILGRIDS_SPATIAL_ESTIMATE' ||
                          dataStatus?['telemetry']?['soilgrids']?['ph_level'] != null)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: Text(
                            'Soil estimate: 250 m spatial grid ($soilGridsCredit).',
                            style: TextStyle(fontSize: 11.5, color: Colors.grey.shade700),
                          ),
                        ),
                      if (intensity is Map && intensity['value'] is num && intensity['unit'] == '%')
                        Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: Text(
                            'District cropping intensity (${intensity['region']}, ${intensity['applicable_season']}): ${intensity['value']}% (Kerala DES).',
                            style: TextStyle(fontSize: 11.5, color: Colors.grey.shade700),
                          ),
                        ),
                      if (history is Map && history.isNotEmpty)
                        for (final entry in history.entries)
                          if (entry.value is Map && entry.value['value'] is num && entry.value['unit'] == 't/ha')
                            Padding(
                              padding: const EdgeInsets.only(bottom: 4),
                              child: Row(
                                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                children: [
                                  Expanded(
                                    child: Text(
                                      '${entry.key} (${entry.value['region']}, ${entry.value['applicable_season']})',
                                      style: TextStyle(fontSize: 11.5, color: Colors.grey.shade700),
                                    ),
                                  ),
                                  Text(
                                    '${entry.value['value']} t/ha',
                                    style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600),
                                  ),
                                ],
                              ),
                            ),
                      for (final w in staleWarnings)
                        Padding(
                          padding: const EdgeInsets.only(top: 4),
                          child: Align(
                            alignment: Alignment.centerLeft,
                            child: Text(
                              '• $w',
                              style: const TextStyle(fontSize: 11.5, color: Color(0xFF9A5B00)),
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
            ],
          ],
        ),
        ),
      ),
    );
  }

  Widget _buildOnboardingPrompt() {
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(24),
        child: Card(
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.agriculture_outlined, size: 52, color: Color(0xFF1B5E20)),
                const SizedBox(height: 14),
                const Text(
                  'Complete Your Farm Profile',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
                  textAlign: TextAlign.center,
                ),
                const SizedBox(height: 8),
                const Text(
                  'No saved farm location or plots were found for your account. Complete farm onboarding first so decision planning uses your verified farm profile.',
                  textAlign: TextAlign.center,
                  style: TextStyle(fontSize: 13),
                ),
                const SizedBox(height: 18),
                ElevatedButton.icon(
                  onPressed: _openOnboarding,
                  icon: const Icon(Icons.add_business),
                  label: const Text('Complete Farm Onboarding'),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildSavedFarmContextCard(SavedFarmProfile farm) {
    final shc = farm.latestSoilHealthCard;
    return Container(
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: const Color(0xFFD7E8DC)),
        boxShadow: [
          BoxShadow(
            color: const Color(0xFF1B5E20).withValues(alpha: 0.05),
            blurRadius: 12,
            offset: const Offset(0, 4),
          ),
        ],
      ),
      child: Material(
        type: MaterialType.transparency,
        borderRadius: BorderRadius.circular(20),
        clipBehavior: Clip.antiAlias,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Container(
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      color: const Color(0xFFE8F5E9),
                    borderRadius: BorderRadius.circular(11),
                  ),
                  child: const Icon(Icons.verified_user_rounded, color: Color(0xFF1B5E20), size: 19),
                ),
                const SizedBox(width: 10),
                const Expanded(
                  child: Text(
                    'Authoritative Farm Context',
                    style: TextStyle(fontSize: 15.5, fontWeight: FontWeight.w800, color: Color(0xFF12251D)),
                  ),
                ),
                TextButton.icon(
                  onPressed: _openOnboarding,
                  style: TextButton.styleFrom(
                    backgroundColor: const Color(0xFFF1F8F3),
                    foregroundColor: const Color(0xFF1B5E20),
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                  ),
                  icon: const Icon(Icons.edit_outlined, size: 15),
                  label: const Text('Update Farm', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700)),
                ),
              ],
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                const Icon(Icons.location_on_outlined, size: 16, color: Color(0xFF2E7D32)),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    '${farm.district ?? "-"}, ${farm.state ?? "-"}'
                    '${(farm.subDistrict?.isNotEmpty ?? false) ? " (${farm.subDistrict})" : ""}',
                    style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5, color: Color(0xFF12251D)),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
              decoration: BoxDecoration(
                color: farm.farmAreaComplete ? const Color(0xFFF4FAF5) : const Color(0xFFFFF8E1),
                borderRadius: BorderRadius.circular(12),
                border: Border.all(
                  color: farm.farmAreaComplete ? const Color(0xFFD7E8DC) : const Color(0xFFFFE082),
                ),
              ),
              child: Text(
                farm.farmAreaComplete
                    ? 'Total Area: ${farm.totalAcreage?.toStringAsFixed(2) ?? "-"} acres '
                      '(${farm.totalAreaHa?.toStringAsFixed(4) ?? "-"} ha) • ${farm.plots.length} plot(s)'
                    : 'Farm Area Incomplete (${farm.plots.length} plot(s)) — explicit area input required below.',
                style: TextStyle(
                  fontSize: 12.5,
                  color: farm.farmAreaComplete ? const Color(0xFF1A3A2A) : Colors.orange.shade900,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
            if (farm.defaultSoilType != null || farm.defaultWaterSource != null) ...[
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                children: [
                  _buildEvidenceChip(
                    icon: Icons.layers_outlined,
                    label: 'Soil',
                    value: farm.defaultSoilType ?? 'Not specified',
                    available: farm.defaultSoilType != null,
                  ),
                  _buildEvidenceChip(
                    icon: Icons.water_drop_outlined,
                    label: 'Water',
                    value: farm.defaultWaterSource ?? 'Not specified',
                    available: farm.defaultWaterSource != null,
                  ),
                ],
              ),
            ],
            const SizedBox(height: 8),
            if (shc != null)
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 8),
                decoration: BoxDecoration(
                  color: const Color(0xFFEAF7EE),
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Text(
                  'Latest Soil Health Card (#${shc.id}${shc.testingLabName != null ? " - ${shc.testingLabName}" : ""}): '
                  'pH ${shc.phLevel?.toStringAsFixed(2) ?? "Not reported"}, '
                  'OC ${shc.organicCarbonPercent != null ? "${shc.organicCarbonPercent!.toStringAsFixed(2)}%" : "Not reported"}',
                  style: TextStyle(fontSize: 12, color: Colors.green.shade900, fontWeight: FontWeight.w600),
                ),
              )
            else
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 8),
                decoration: BoxDecoration(
                  color: const Color(0xFFFFF6E5),
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Text(
                  'Soil Source: Regional survey / spatial estimate (no laboratory Soil Health Card uploaded).',
                  style: TextStyle(fontSize: 12, color: Colors.orange.shade900),
                ),
              ),
            for (final w in farm.warnings)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(Icons.warning_amber_rounded, size: 15, color: Colors.orange.shade800),
                    const SizedBox(width: 6),
                    Expanded(
                      child: Text(w, style: TextStyle(fontSize: 12, color: Colors.orange.shade900)),
                    ),
                  ],
                ),
              ),
          ],
        ),
        ),
      ),
    );
  }

  Widget _buildDecisionInputCard(SavedFarmProfile farm) {
    final areaRequiredFromUser = !farm.farmAreaComplete || farm.totalAcreage == null;

    return Card(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Season & Decision Parameters',
              style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 12),

            if (areaRequiredFromUser) ...[
              Row(
                children: [
                  Expanded(
                    flex: 2,
                    child: TextField(
                      controller: _farmAreaController,
                      keyboardType: const TextInputType.numberWithOptions(decimal: true),
                      decoration: const InputDecoration(
                        labelText: 'Farm Area *',
                        border: OutlineInputBorder(),
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: DropdownButtonFormField<String>(
                      initialValue: _areaUnit,
                      decoration: const InputDecoration(labelText: 'Unit', border: OutlineInputBorder()),
                      items: const [
                        DropdownMenuItem(value: 'acres', child: Text('acres')),
                        DropdownMenuItem(value: 'ha', child: Text('ha')),
                        DropdownMenuItem(value: 'cents', child: Text('cents')),
                      ],
                      onChanged: (v) => setState(() => _areaUnit = v ?? 'acres'),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),
            ],

            DropdownButtonFormField<String?>(
              initialValue: _selectedSeason,
              decoration: const InputDecoration(labelText: 'Season (Optional)', border: OutlineInputBorder()),
              items: [
                const DropdownMenuItem<String?>(value: null, child: Text('Not specified')),
                ..._seasons.map((s) => DropdownMenuItem<String?>(value: s, child: Text(s))),
              ],
              onChanged: (v) => setState(() => _selectedSeason = v),
            ),
            const SizedBox(height: 12),

            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _plantingMonthController,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(
                      labelText: 'Planting Month (1-12)',
                      border: OutlineInputBorder(),
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: TextField(
                    controller: _maxDurationController,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(
                      labelText: 'Max Duration (Days)',
                      border: OutlineInputBorder(),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),

            const Text('Crops (Leave unselected to evaluate all)', style: TextStyle(fontWeight: FontWeight.w600, fontSize: 12)),
            const SizedBox(height: 6),
            Wrap(
              spacing: 6,
              children: _supportedCrops.map((crop) {
                final selected = _selectedCrops.contains(crop);
                return FilterChip(
                  label: Text(crop),
                  selected: selected,
                  onSelected: (val) {
                    setState(() {
                      if (val) {
                        _selectedCrops.add(crop);
                      } else {
                        _selectedCrops.remove(crop);
                      }
                    });
                  },
                );
              }).toList(),
            ),
            const SizedBox(height: 14),

            // Tri-state irrigation availability (NEVER inferred from water_source)
            const Text('Current Irrigation Availability (Tri-state)', style: TextStyle(fontWeight: FontWeight.w600, fontSize: 12)),
            const SizedBox(height: 6),
            SegmentedButton<bool?>(
              segments: const [
                ButtonSegment<bool?>(value: null, label: Text('Unknown')),
                ButtonSegment<bool?>(value: true, label: Text('Yes')),
                ButtonSegment<bool?>(value: false, label: Text('No')),
              ],
              selected: {_irrigationAvailable},
              onSelectionChanged: (sel) {
                setState(() => _irrigationAvailable = sel.first);
              },
            ),
            const SizedBox(height: 12),

            // Water quantity + required scope for per-ha units
            Row(
              children: [
                Expanded(
                  flex: 2,
                  child: TextField(
                    controller: _availableWaterController,
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    decoration: const InputDecoration(
                      labelText: 'Available Water (Optional)',
                      border: OutlineInputBorder(),
                    ),
                    onChanged: (_) => setState(() {}),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: DropdownButtonFormField<String>(
                    initialValue: _waterUnit,
                    decoration: const InputDecoration(labelText: 'Unit', border: OutlineInputBorder()),
                    items: const [
                      DropdownMenuItem(value: 'm3', child: Text('m3')),
                      DropdownMenuItem(value: 'm3/ha', child: Text('m3/ha')),
                      DropdownMenuItem(value: 'mm', child: Text('mm')),
                    ],
                    onChanged: (v) => setState(() => _waterUnit = v ?? 'm3'),
                  ),
                ),
              ],
            ),
            if (_waterUnit == 'm3/ha' || _waterUnit == 'mm') ...[
              const SizedBox(height: 10),
              DropdownButtonFormField<String>(
                initialValue: _waterAreaScope == 'unspecified' ? null : _waterAreaScope,
                decoration: const InputDecoration(
                  labelText: 'Water Area Scope * (required for per-ha / mm)',
                  border: OutlineInputBorder(),
                ),
                items: const [
                  DropdownMenuItem(value: 'per_total_farm_ha', child: Text('Per Total Farm Hectare')),
                  DropdownMenuItem(value: 'per_cultivated_ha', child: Text('Per Cultivated Hectare')),
                ],
                onChanged: (v) => setState(() => _waterAreaScope = v ?? 'unspecified'),
              ),
            ],
            const SizedBox(height: 10),
            TextField(
              controller: _effectiveRainfallController,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: const InputDecoration(
                labelText: 'Effective Rainfall (mm, Optional)',
                border: OutlineInputBorder(),
              ),
            ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Enforce Water Budget Constraint', style: TextStyle(fontSize: 13)),
              value: _waterBudgetEnforced,
              onChanged: (v) => setState(() => _waterBudgetEnforced = v),
            ),

            // Optional Budget Constraint
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Configure Working-Capital Budget', style: TextStyle(fontSize: 13)),
              value: _enableBudget,
              onChanged: (v) => setState(() => _enableBudget = v),
            ),
            if (_enableBudget) ...[
              Row(
                children: [
                  Expanded(
                    flex: 2,
                    child: TextField(
                      controller: _budgetController,
                      keyboardType: const TextInputType.numberWithOptions(decimal: true),
                      decoration: const InputDecoration(
                        labelText: 'Available Budget (INR)',
                        border: OutlineInputBorder(),
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: DropdownButtonFormField<String>(
                      initialValue: _budgetUnit,
                      decoration: const InputDecoration(labelText: 'Unit', border: OutlineInputBorder()),
                      items: const [
                        DropdownMenuItem(value: 'INR', child: Text('INR')),
                        DropdownMenuItem(value: 'INR/ha', child: Text('INR/ha')),
                      ],
                      onChanged: (v) => setState(() => _budgetUnit = v ?? 'INR'),
                    ),
                  ),
                ],
              ),
              if (_budgetUnit == 'INR/ha') ...[
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  initialValue: _budgetAreaScope == 'unspecified' ? null : _budgetAreaScope,
                  decoration: const InputDecoration(
                    labelText: 'Budget Area Scope *',
                    border: OutlineInputBorder(),
                  ),
                  items: const [
                    DropdownMenuItem(value: 'per_total_farm_ha', child: Text('Per Total Farm Hectare')),
                    DropdownMenuItem(value: 'per_cultivated_ha', child: Text('Per Cultivated Hectare')),
                  ],
                  onChanged: (v) => setState(() => _budgetAreaScope = v ?? 'unspecified'),
                ),
              ],
            ],

            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: const Text('Soil, Climate, Bounds & Preferences (Optional)', style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600)),
              children: [
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _soilPhController,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        decoration: const InputDecoration(labelText: 'Soil pH (0-14)', border: OutlineInputBorder()),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: TextField(
                        controller: _organicCarbonController,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        decoration: const InputDecoration(labelText: 'Organic Carbon %', border: OutlineInputBorder()),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<String?>(
                  initialValue: _selectedDrainage,
                  decoration: const InputDecoration(labelText: 'Drainage', border: OutlineInputBorder()),
                  items: const [
                    DropdownMenuItem<String?>(value: null, child: Text('Not specified')),
                    DropdownMenuItem<String?>(value: 'WELL_DRAINED', child: Text('WELL_DRAINED')),
                    DropdownMenuItem<String?>(value: 'MODERATE', child: Text('MODERATE')),
                    DropdownMenuItem<String?>(value: 'POOR', child: Text('POOR')),
                  ],
                  onChanged: (v) => setState(() => _selectedDrainage = v),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Allow Regional Soil Estimate', style: TextStyle(fontSize: 13)),
                  value: _useRegionalSoilEstimate,
                  onChanged: (v) => setState(() => _useRegionalSoilEstimate = v),
                ),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _tempController,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        decoration: const InputDecoration(labelText: 'Temp (°C)', border: OutlineInputBorder()),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: TextField(
                        controller: _rainfallController,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        decoration: const InputDecoration(labelText: 'Rain (mm)', border: OutlineInputBorder()),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: TextField(
                        controller: _humidityController,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        decoration: const InputDecoration(labelText: 'Humidity %', border: OutlineInputBorder()),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<String?>(
                  initialValue: _boundCrop,
                  decoration: const InputDecoration(labelText: 'Optional Crop Area Bound', border: OutlineInputBorder()),
                  items: [
                    const DropdownMenuItem<String?>(value: null, child: Text('None')),
                    ..._supportedCrops.map((c) => DropdownMenuItem<String?>(value: c, child: Text(c))),
                  ],
                  onChanged: (v) => setState(() => _boundCrop = v),
                ),
                if (_boundCrop != null) ...[
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _boundMinController,
                          keyboardType: const TextInputType.numberWithOptions(decimal: true),
                          decoration: const InputDecoration(labelText: 'Min Area', border: OutlineInputBorder()),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: TextField(
                          controller: _boundMaxController,
                          keyboardType: const TextInputType.numberWithOptions(decimal: true),
                          decoration: const InputDecoration(labelText: 'Max Area', border: OutlineInputBorder()),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: DropdownButtonFormField<String>(
                          initialValue: _boundUnit,
                          decoration: const InputDecoration(labelText: 'Unit', border: OutlineInputBorder()),
                          items: const [
                            DropdownMenuItem(value: 'ha', child: Text('ha')),
                            DropdownMenuItem(value: 'acres', child: Text('acres')),
                          ],
                          onChanged: (v) => setState(() => _boundUnit = v ?? 'ha'),
                        ),
                      ),
                    ],
                  ),
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Must plant minimum area', style: TextStyle(fontSize: 13)),
                    value: _boundMustPlant,
                    onChanged: (v) => setState(() => _boundMustPlant = v),
                  ),
                ],
                DropdownButtonFormField<String>(
                  initialValue: _riskPreference,
                  decoration: const InputDecoration(labelText: 'Risk Preference', border: OutlineInputBorder()),
                  items: const [
                    DropdownMenuItem(value: 'CONSERVATIVE', child: Text('CONSERVATIVE')),
                    DropdownMenuItem(value: 'BALANCED', child: Text('BALANCED')),
                    DropdownMenuItem(value: 'AGGRESSIVE', child: Text('AGGRESSIVE')),
                  ],
                  onChanged: (v) => setState(() => _riskPreference = v ?? 'BALANCED'),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Include Conditional Crops', style: TextStyle(fontSize: 13)),
                  value: _includeConditionalCrops,
                  onChanged: (v) => setState(() => _includeConditionalCrops = v),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Allow Scale-of-Finance Estimates', style: TextStyle(fontSize: 13)),
                  value: _allowScaleOfFinance,
                  onChanged: (v) => setState(() => _allowScaleOfFinance = v),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Allow Validated Price Forecast', style: TextStyle(fontSize: 13)),
                  value: _allowValidatedForecast,
                  onChanged: (v) => setState(() => _allowValidatedForecast = v),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Run Sensitivity Analysis', style: TextStyle(fontSize: 13)),
                  value: _runSensitivity,
                  onChanged: (v) => setState(() => _runSensitivity = v),
                ),
              ],
            ),

            if (_formError != null) ...[
              const SizedBox(height: 10),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: Colors.red.shade50,
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: Colors.red.shade300),
                ),
                child: Text(_formError!, style: TextStyle(color: Colors.red.shade900, fontSize: 12)),
              ),
            ],

            const SizedBox(height: 14),
            SizedBox(
              width: double.infinity,
              height: 48,
              child: ElevatedButton.icon(
                onPressed: _isSubmittingPlan ? null : _submitDecisionPlan,
                icon: const Icon(Icons.analytics_outlined),
                label: const Text('Generate Farm Decision Plan'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
