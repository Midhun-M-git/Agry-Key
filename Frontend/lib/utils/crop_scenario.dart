import '../services/planting_cycle.dart';
import '../services/market_service.dart' show MarketPrice;

// Kerala DES 2023–24 tables 2.1.1–3.9, 2.4.7 and 2.5.7 (Cost A per ha).
// Fertilizer incl. manure is the state reference, not an additional cost.
// https://ecostat.kerala.gov.in/storage/publications/1905.pdf
const _districts = [
  'thiruvananthapuram',
  'kollam',
  'pathanamthitta',
  'alappuzha',
  'kottayam',
  'idukki',
  'ernakulam',
  'thrissur',
  'palakkad',
  'malappuram',
  'kozhikode',
  'wayanad',
  'kannur',
  'kasaragod'
];
const _costs = {
  'banana': [
    233554,
    242183,
    217814,
    222833,
    150703,
    193535,
    340144,
    314738,
    208841,
    289070,
    308814,
    190821,
    311399,
    230527
  ],
  'tapioca': [
    143020,
    138408,
    208210,
    142551,
    141455,
    150026,
    312743,
    139496,
    142963,
    137824,
    213173,
    105859,
    229297,
    95355
  ],
  'PUNCHA': [
    116889,
    113804,
    61040,
    73604,
    82599,
    85047,
    75174,
    75853,
    68573,
    97751,
    83043,
    178066,
    116925,
    83973
  ],
  'MUNDAKAN': [
    105251,
    119372,
    72886,
    58527,
    71990,
    82036,
    78598,
    79471,
    66165,
    102009,
    70340,
    120068,
    104874,
    94906
  ],
  'VIRIPPU': [
    94119,
    110794,
    95529,
    89248,
    75893,
    62754,
    68310,
    68091,
    72170,
    90777,
    65500,
    null,
    92364,
    95200
  ],
};
// Ginger Cost A, DES 2023–24 table A2.9 row 11 (PDF p.224).
const _gingerPaid = [
  161013,
  292192,
  207149,
  175202,
  226545,
  160532,
  371312,
  207028,
  256421,
  223828,
  215528,
  546995,
  271897,
  225402
];
int? districtPaidCost(String district, String key) {
  final i = _districts.indexOf(district.toLowerCase());
  if (i < 0) return null;
  return key == 'ginger' ? _gingerPaid[i] : _costs[key]?[i];
}

const _fertilizer = {
  'banana': 57130,
  'tapioca': 36846,
  'PUNCHA': 8550,
  'MUNDAKAN': 9412,
  'VIRIPPU': 9584
};
// Same criteria and marketable fractions as agricultural_data_service.py
// and financial_decision_service.py. Never treat a spot quote as a forecast.
const _profiles = {
  'banana': (
    crop: 'Banana',
    sold: 0.90,
    ha: 0.04,
    ph: 5.0,
    maxPh: 7.5,
    min: 16,
    max: 38,
    irrigated: true,
    soils: [
      // TNAU Banana Expert System: loam requires drainage and irrigation checks.
      // https://www.agritech.tnau.ac.in/expert_system/banana/cultivation.html
      'LOAM', 'LOAMY',
      'ALLUVIAL',
      'RIVERINE_ALLUVIAL',
      'RED_LOAMY',
      'CLAY_LOAM',
      'LATERITE',
      'SANDY_LOAM',
      'BLACK_COTTON_SOIL'
    ]
  ),
  'paddy': (
    crop: 'Paddy (Dhan) Common',
    sold: 0.94,
    ha: 0.10,
    ph: 4.8,
    maxPh: 7.5,
    min: 18,
    max: 37,
    irrigated: true,
    soils: [
      'ALLUVIAL',
      'RIVERINE_ALLUVIAL',
      'CLAY',
      'CLAY_LOAM',
      'BLACK_COTTON_SOIL',
      'LATERITE',
      'RED_LOAMY',
      'SANDY_LOAM'
    ]
  ),
  'tapioca': (
    crop: 'Cassava / Tapioca',
    sold: 0.93,
    ha: 0.04,
    ph: 4.8,
    maxPh: 7.2,
    min: 20,
    max: 38,
    irrigated: false,
    soils: ['LATERITE', 'RED_LOAMY', 'SANDY_LOAM', 'ALLUVIAL', 'HILL_SOIL']
  ),
};

({String crop, double sold})? saleBasis(String id) {
  final profile = _profiles[id];
  return profile == null ? null : (crop: profile.crop, sold: profile.sold);
}

typedef Quote = ({double price, String day, int markets});
Map<String, Quote> localQuotes(List rows, String district, DateTime now) {
  final grouped = <String, Map<String, Map<String, List<double>>>>{};
  final today = now.toUtc().add(const Duration(hours: 5, minutes: 30));
  for (final r in rows.whereType<Map>()) {
    final name = r['crop'], amount = r['modal_price'], market = r['mandi'];
    final source = '${r['official_source']}'.toLowerCase();
    final stamp = r['observation_date'];
    if (r['validation_status'] != 'VALID' ||
        r['state'] != 'Kerala' ||
        r['district'] != district ||
        !source.contains('agmarknet') ||
        RegExp('demo|synthetic|benchmark').hasMatch(source) ||
        name is! String ||
        market is! String ||
        market.trim().isEmpty ||
        stamp is! String ||
        amount is! num ||
        amount <= 0 ||
        !amount.isFinite) {
      continue;
    }
    final date = DateTime.tryParse(stamp);
    if (date == null) continue;
    final age = DateTime.utc(today.year, today.month, today.day)
        .difference(DateTime.utc(date.year, date.month, date.day))
        .inDays;
    if (age < 0 || age > 7) continue;
    final kg = const {'quintal': 100, 'kg': 1, 'tonne': 1000}[r['unit']];
    if (kg == null) continue;
    ((grouped[name] ??= {})[stamp] ??= {})
        .putIfAbsent(market, () => [])
        .add(amount / kg);
  }
  double median(List<double> v) {
    v.sort();
    return (v[(v.length - 1) ~/ 2] + v[v.length ~/ 2]) / 2;
  }

  final result = <String, Quote>{};
  for (final entry in grouped.entries) {
    final day = (entry.value.keys.toList()..sort()).last;
    final markets = entry.value[day]!;
    result[entry.key] = (
      price: median(markets.values.map(median).toList()),
      day: day,
      markets: markets.length
    );
  }
  return result;
}

// Reuse the mandi median for saved phone observations. A quote describes
// one district and day, never the expected price at harvest.
Map<String, Quote> savedPlotQuotes(
        List<MarketPrice> prices, String district, DateTime now) =>
    localQuotes([
      for (final p in prices)
        if (p.validated &&
            _profiles.values.any((profile) => profile.crop == p.crop))
          {
            'crop': p.crop,
            'state': p.state,
            'district': p.district,
            'modal_price': p.price,
            'mandi': p.mandi?.trim().toLowerCase(),
            'unit': p.unit,
            'official_source': p.source,
            'observation_date': p.observationDate,
            'validation_status': 'VALID',
          }
    ], district, now);

void mergePlotQuotes(
    Map<String, dynamic> planning, String district, Map<String, Quote> saved) {
  if (saved.isEmpty || planning['plot_state'] != 'Kerala') return;
  final remote = planning['recent_plot_quotes'];
  final combined = <String, dynamic>{
    if (remote is Map) ...Map<String, dynamic>.from(remote)
  };
  for (final entry in saved.entries) {
    final old = combined[entry.key];
    final fresh = entry.value;
    if (old is Map &&
        old['district'] == district &&
        old['day'] is String &&
        old['source'] == 'Agmarknet' &&
        old['markets'] is int &&
        old['inr_per_kg'] is num &&
        old['inr_per_kg'] > 0 &&
        (old['day'].compareTo(fresh.day) > 0 ||
            (old['day'] == fresh.day && old['markets'] > fresh.markets))) {
      continue;
    }
    combined[entry.key] = {
      'district': district,
      'source': 'Agmarknet',
      'day': fresh.day,
      'markets': fresh.markets,
      'inr_per_kg': fresh.price
    };
  }
  planning['recent_plot_quotes'] = combined;
}

class CropScenario {
  final String id, district, year, soil;
  final double acres, yieldRate, fraction;
  final int cost, fertilizer;
  final Quote quote;
  final num? ph, temp;
  final bool? irrigation;
  final bool canCompare;
  final bool temperatureRisk;
  final bool historicalPreview;
  final bool soilMatches;
  bool get ready =>
      !historicalPreview && canCompare && irrigation == true && margin > 0;
  bool get conditional =>
      !temperatureRisk &&
      margin > 0 &&
      (soilMatches || soil.isEmpty || soil == 'UNKNOWN');
  final int plotHarvests;
  final double? districtRate;
  CropScenario(
      this.id,
      this.district,
      this.year,
      this.soil,
      this.acres,
      this.yieldRate,
      this.fraction,
      this.cost,
      this.fertilizer,
      this.quote,
      this.ph,
      this.temp,
      this.irrigation,
      this.canCompare,
      {this.temperatureRisk = false,
      this.historicalPreview = false,
      this.soilMatches = true,
      this.plotHarvests = 0,
      this.districtRate});
  double get saleKg => acres * 0.40468564224 * yieldRate * 1000 * fraction;
  int get sales => (saleKg * quote.price).round();
  int get margin => sales - cost;
  int get downside => (saleKg * quote.price * 0.8).round() - cost;
  double get breakEven => cost / saleKg;
  String minimumBid([num extras = 0]) =>
      (((cost + extras) / saleKg * 100).ceil() / 100).toStringAsFixed(2);
}

({double rate, int count})? plotHistory(
    Map status, String crop, DateTime indiaNow) {
  final t = status['telemetry'];
  if (t is! Map ||
      status['plot_id'] == null ||
      t['yield_plot_id'] != status['plot_id'] ||
      status['cache_expired'] == true ||
      t['plot_yields'] is! Map) {
    return null;
  }
  final record = t['plot_yields'][crop];
  if (record is! Map || record['source'] != 'FARMER_CONFIRMED') return null;
  final rate = record['yield_t_ha'],
      count = record['harvests'],
      day = record['latest'];
  final date = day is String ? DateTime.tryParse('${day}T00:00:00Z') : null;
  if (date == null ||
      date.toIso8601String().split('T').first != day ||
      date.isAfter(indiaNow) ||
      indiaNow.difference(date).inDays > 730 ||
      count is! int ||
      count < 3 ||
      rate is! num ||
      !rate.isFinite ||
      rate <= 0 ||
      rate > 150) {
    return null;
  }
  return (rate: rate.toDouble(), count: count);
}

List<CropScenario> cropScenarios(
    Map status, Map<String, Quote> quotes, String? current) {
  final data = status['telemetry'],
      district = status['plot_district'],
      history = status['district_yield_history'];
  if (status['plot_state'] != 'Kerala' ||
      district is! String ||
      data is! Map ||
      history is! Map ||
      status['recommendation_status'] == 'BUDGET_CONSTRAINED' ||
      (status['calendar_only'] == true &&
          status['historical_preview'] != true)) {
    return [];
  }
  final index = _districts.indexOf(district.toLowerCase());
  final acres = data['area_acres'], candidates = data['seasonal_candidates'];
  if (index < 0 ||
      acres is! num ||
      !acres.isFinite ||
      acres <= 0 ||
      candidates is! List) {
    return [];
  }
  final hectares = acres * 0.40468564224;
  final soilData = data['screening_soil'] ?? data['soilgrids'];
  final ph = status['lab_ph'] ?? soilData?['ph_level'];
  final temp =
      data['open_meteo']?['temperature_c'] ?? status['recent_temperature'];
  final soil = (status['plot_soil'] ?? soilData?['soil_texture'] ?? '')
      .toString()
      .trim()
      .toUpperCase()
      .replaceAll(' ', '_');
  final irrigation = status['irrigation'];
  final result = <CropScenario>[];
  for (final id in candidates.whereType<String>()) {
    final profile = _profiles[id];
    if (profile == null ||
        sameCrop(current, id, profile.crop) ||
        (current != null &&
            current.trim() ==
                const {
                  'paddy': 'നെല്ല്',
                  'banana': 'വാഴ',
                  'tapioca': 'കപ്പ'
                }[id]) ||
        hectares < profile.ha ||
        (profile.irrigated && irrigation == false)) {
      continue;
    }
    final ref = history[profile.crop], quote = quotes[profile.crop];
    if (ref is! Map ||
        ref['unit'] != 't/ha' ||
        ref['region'] != district ||
        ref['missing_status'] != 'AVAILABLE' ||
        !'${ref['source']}'.startsWith('Kerala DES EARAS') ||
        quote == null) {
      continue;
    }
    final rate = ref['value'];
    if (rate is! num ||
        !rate.isFinite ||
        rate <= 0 ||
        ref['applicable_season'] is! String) {
      continue;
    }
    final key = id == 'paddy' ? (data['seasonal_details']?[id]?['window']) : id;
    final perHa = _costs[key]?[index];
    if (perHa == null) continue;
    if (ph is num && (ph < profile.ph || ph > profile.maxPh)) continue;
    if (temp is num && (temp < profile.min || temp > profile.max)) continue;
    final forecast = data['crop_outlook']?[id];
    final days = forecast?['forecast_days'];
    final risky = days is int &&
        days > 0 &&
        forecast['temperature_days_in_range'] != days;
    final blockers = status['crop_financial_gate_results'];
    final denied = blockers is List &&
        blockers.whereType<Map>().any((row) {
          if (row['crop_id'] != id) return false;
          final gates = row['blocking_evidence'] as List? ?? [];
          if (row['status'] == 'BUDGET_CONSTRAINED' ||
              gates.contains('budget_match')) {
            return true;
          }
          if (!gates.contains('crop_feasibility')) return false;
          // Older servers rejected generic loam. Permit a planning calculation
          // only when every other reason is a missing measurement, never a failure.
          final reasons = row['explanation'];
          if (id != 'banana' ||
              !const {'LOAM', 'LOAMY'}.contains(soil) ||
              reasons is! List ||
              reasons.isEmpty) {
            return true;
          }
          const unknowns = {
            'nitrogen_kg_ha',
            'phosphorus_kg_ha',
            'potassium_kg_ha',
            'drainage',
            'irrigation_available',
            'total_crop_water_demand_m3_per_ha',
            'effective_rainfall_m3_per_ha',
            'seasonal_climate_temperature_c',
            'seasonal_climate_rainfall_mm',
            'cultivation_cost_per_ha_inr'
          };
          return reasons.any((reason) =>
              !unknowns.contains(reason) &&
              !reason.toString().startsWith(
                  "Soil type '$soil' is incompatible with Banana (supported:"));
        });
    if (denied) continue;
    final cost = (hectares * perHa).round();
    if (status['budget'] is num && cost > status['budget']) continue;
    // Use a lower, consistent farm history for planning. Never boost projected
    // sales above the district reference on self-reported harvests alone.
    final own = plotHistory(status, id,
        DateTime.now().toUtc().add(const Duration(hours: 5, minutes: 30)));
    final personal = own != null && own.rate < rate;
    result.add(CropScenario(
        id,
        district,
        ref['applicable_season'],
        soil,
        acres.toDouble(),
        personal ? own.rate : rate.toDouble(),
        profile.sold,
        cost,
        (hectares * _fertilizer[key]!).round(),
        quote,
        ph is num ? ph : null,
        temp is num ? temp : null,
        profile.irrigated ? irrigation : true,
        !risky && ph is num && temp is num && profile.soils.contains(soil),
        temperatureRisk: risky,
        historicalPreview: status['historical_preview'] == true,
        soilMatches: profile.soils.contains(soil),
        plotHarvests: personal ? own.count : 0,
        districtRate: rate.toDouble()));
  }
  // Prefer a positive margin even with a 20% price drop. This is a stress
  // test, not a probability or a calibrated price prediction.
  result.sort((a, b) {
    final safety = (b.downside > 0 ? 1 : 0).compareTo(a.downside > 0 ? 1 : 0);
    return safety != 0 ? safety : b.margin.compareTo(a.margin);
  });
  return result;
}
