// Kerala profile subset from agricultural_data_service.py. Typical durations
// from KAU_ICAR_SUPPLEMENTAL_METADATA in catalog_adapter.py. Used only for
// screening server-listed alternatives, never for yield or return estimates.
const seasonalProfiles = {
  'paddy': (
    days: 120,
    hectares: 0.1,
    irrigation: true,
    ph: (4.8, 7.5),
    ideal: (5.5, 6.5),
    temp: (18.0, 37.0),
    preferred: [
      'ALLUVIAL',
      'RIVERINE_ALLUVIAL',
      'CLAY',
      'CLAY_LOAM',
      'BLACK_COTTON_SOIL'
    ],
    tolerated: ['LATERITE', 'RED_LOAMY', 'SANDY_LOAM']
  ),
  'banana': (
    days: 360,
    hectares: 0.04,
    irrigation: true,
    ph: (5.0, 7.5),
    ideal: (5.5, 6.5),
    temp: (16.0, 38.0),
    preferred: ['ALLUVIAL', 'RIVERINE_ALLUVIAL', 'RED_LOAMY', 'CLAY_LOAM'],
    tolerated: ['LATERITE', 'SANDY_LOAM', 'BLACK_COTTON_SOIL', 'LOAM', 'LOAMY']
  ),
  'groundnut': (
    days: 105,
    hectares: 0.08,
    irrigation: false,
    ph: (5.5, 8.0),
    ideal: (6.0, 7.5),
    temp: (20.0, 38.0),
    preferred: ['SANDY_LOAM', 'RED_LOAMY', 'BLACK_COTTON_SOIL'],
    tolerated: ['LATERITE', 'ALLUVIAL']
  ),
  'tapioca': (
    days: 270,
    hectares: 0.04,
    irrigation: false,
    ph: (4.8, 7.2),
    ideal: (5.5, 6.5),
    temp: (20.0, 38.0),
    preferred: ['LATERITE', 'RED_LOAMY', 'SANDY_LOAM'],
    tolerated: ['ALLUVIAL', 'HILL_SOIL']
  ),
  'ginger': (
    days: 255,
    hectares: 0.02,
    irrigation: false,
    ph: (5.0, 7.0),
    ideal: (5.5, 6.5),
    temp: (18.0, 35.0),
    preferred: ['RED_LOAMY', 'LATERITE', 'HILL_SOIL', 'SANDY_LOAM'],
    tolerated: ['ALLUVIAL']
  ),
};

class SeasonalFit {
  final String id;
  final bool preferredPh;
  final bool preferredSoil;
  final int days;
  final int forecast;
  final double? ph;
  const SeasonalFit(this.id, this.preferredPh, this.preferredSoil, this.days,
      this.forecast, this.ph);

  // Prefer the field match. Shorter time to harvest breaks an otherwise
  // equal match. Incomplete forecasts never earn extra points.
  int compare(SeasonalFit other) {
    if (preferredSoil != other.preferredSoil) return preferredSoil ? -1 : 1;
    if (preferredPh != other.preferredPh) return preferredPh ? -1 : 1;
    if ((forecast == 7) != (other.forecast == 7)) return forecast == 7 ? -1 : 1;
    return days.compareTo(other.days);
  }

  static SeasonalFit? check(Map status, String id, Map info, String today) {
    if (status['calendar_only'] == true) return null;
    return _screen(status, id, info, today, calendar: false);
  }

  // A local calendar can identify crops to check, never a financial winner.
  static SeasonalFit? calendarMatch(
      Map status, String id, Map info, String today) {
    final district = status['plot_district'];
    if (status['calendar_only'] != true ||
        status['calendar_month'] != DateTime.tryParse(today)?.month ||
        status['snapshot_utc'] != null ||
        status['explicit_ideas'] == true ||
        status['recommendation_status'] != null ||
        district is! String ||
        district.trim().isEmpty ||
        info['region'] != 'Kerala' ||
        status['irrigation'] is! bool ||
        (seasonalProfiles[id]?.irrigation == true &&
            status['irrigation'] != true)) {
      return null;
    }
    return _screen(status, id, info, today, calendar: true);
  }

  static SeasonalFit? _screen(Map status, String id, Map info, String today,
      {required bool calendar}) {
    final rule = seasonalProfiles[id];
    final data = status['telemetry'];
    final months = info['planting_months'];
    if (months is List &&
        months.isNotEmpty &&
        !months.contains(DateTime.tryParse(today)?.month)) {
      return null;
    }
    final snapshot = status['snapshot_utc'];
    if (!calendar && (snapshot != null || info['as_of'] != today)) {
      final saved = snapshot is String ? DateTime.tryParse(snapshot) : null;
      // The Kerala banana catalog uses an explicit year-round window.
      final yearRound = id == 'banana' && info['window'] == 'ALL_SEASON';
      if (saved == null ||
          !saved.isUtc ||
          status['recent_temperature'] is! num ||
          months is! List ||
          (months.isEmpty && !yearRound)) {
        return null;
      }
      final age = DateTime.now().toUtc().difference(saved);
      final savedDay = saved
          .add(const Duration(hours: 5, minutes: 30))
          .toIso8601String()
          .split('T')
          .first;
      if (age.isNegative ||
          age >= const Duration(hours: 24) ||
          info['as_of'] != savedDay) {
        return null;
      }
    }
    if (rule == null ||
        data is! Map ||
        status['plot_id'] == null ||
        status['plot_state'] != 'Kerala' ||
        status['cache_expired'] == true ||
        const {
          'BUDGET_CONSTRAINED',
          'LOCATION_REQUIRED',
          'NO_SEASONAL_CANDIDATE'
        }.contains(status['recommendation_status']) ||
        status['geo_resolution_status'] == 'AMBIGUOUS' ||
        info['window'] is! String ||
        (info['window'] as String).isEmpty ||
        (rule.irrigation && status['irrigation'] == false)) {
      return null;
    }
    final excluded = data['excluded'];
    if (excluded is Map && excluded.containsKey(id)) return null;
    final gates = status['crop_financial_gate_results'];
    if (gates is List &&
        gates.whereType<Map>().any((g) =>
            g['crop_id'] == id &&
            (g['status'] == 'BUDGET_CONSTRAINED' ||
                (g['blocking_evidence'] is List &&
                    (g['blocking_evidence'] as List).any((block) =>
                        block == 'budget_match' ||
                        (block == 'crop_feasibility' &&
                            !(g['conditional_field_option'] == true &&
                                g['status'] == 'BLOCKED'))))))) {
      return null;
    }
    final soil = data['screening_soil'] ?? data['soilgrids'];
    final ph = status['lab_ph'] ?? (soil is Map ? soil['ph_level'] : null);
    final area = data['area_acres'];
    if (area is! num ||
        !area.isFinite ||
        area * 0.40468564224 < rule.hectares ||
        (ph != null &&
            (ph is! num ||
                !ph.isFinite ||
                ph < rule.ph.$1 ||
                ph > rule.ph.$2))) {
      return null;
    }
    final texture = (status['plot_soil'] ??
            (soil is Map ? soil['soil_texture'] : null) ??
            '')
        .toString()
        .trim()
        .toUpperCase()
        .replaceAll(' ', '_');
    final preferred = rule.preferred.contains(texture);
    if (!preferred &&
        !rule.tolerated.contains(texture) &&
        seasonalProfiles.values.any((p) =>
            p.preferred.contains(texture) || p.tolerated.contains(texture))) {
      return null;
    }
    final weather = data['open_meteo'];
    final t = status['recent_temperature'] ??
        (weather is Map ? weather['temperature_c'] : null);
    if (t != null &&
        (t is! num || !t.isFinite || t < rule.temp.$1 || t > rule.temp.$2)) {
      return null;
    }
    // Honor narrower plot-specific limits from the server as well.
    bool matches(Object? bounds, num value) =>
        bounds == null ||
        (bounds is List &&
            bounds.length == 2 &&
            bounds[0] is num &&
            bounds[1] is num &&
            value >= bounds[0] &&
            value <= bounds[1]);
    if ((ph is num && !matches(info['ph_range'], ph)) ||
        (t is num && !matches(info['temperature_range_c'], t))) {
      return null;
    }
    final outlook = data['crop_outlook'];
    final row = outlook is Map ? outlook[id] : null;
    int forecast = 0;
    if (row is Map &&
        row['as_of'] == today &&
        row['district'] == status['plot_district'] &&
        row['forecast_days'] is int &&
        row['forecast_days'] > 0 &&
        row['forecast_days'] <= 7) {
      if (row['temperature_days_in_range'] != row['forecast_days']) return null;
      forecast = row['forecast_days'];
    }
    if (t == null && forecast == 0) return null;
    return SeasonalFit(
        id,
        ph is num && ph >= rule.ideal.$1 && ph <= rule.ideal.$2,
        preferred,
        rule.days,
        forecast,
        ph is num ? ph.toDouble() : null);
  }

  String reason(bool ml, bool lab) {
    final water = switch (id) {
      'paddy' => ml
          ? 'വയലിൽ വെള്ളം ഉറപ്പുണ്ടെങ്കിൽ മാത്രം നെല്ല് പരിഗണിക്കൂ.'
          : 'Consider paddy only if you can irrigate the field.',
      'banana' => ml
          ? 'വെള്ളം കിട്ടുകയും കെട്ടിനിൽക്കാതിരിക്കുകയും വേണം.'
          : 'Make sure you can irrigate and water can drain away.',
      _ => ml
          ? 'വെള്ളം കെട്ടിനിൽക്കാത്ത സ്ഥലവും വേണ്ടത്ര ഈർപ്പവും ഉറപ്പാക്കൂ.'
          : 'Check that water drains away and the soil has enough moisture.',
    };
    final source =
        lab ? (ml ? 'പരിശോധിച്ച' : 'tested') : (ml ? 'ഏകദേശ' : 'estimated');
    return [
      water,
      if (ph == null)
        ml
            ? 'നടീൽ സമയവും താപനിലയും ചേരുന്നു. മണ്ണ് ചേരുമോ എന്ന് നടുന്നതിനു മുമ്പ് കൃഷിഭവനിൽ ഉറപ്പാക്കൂ.'
            : 'The planting window and temperatures fit. Check soil suitability with the local agriculture office before planting.'
      else
        ml
            ? 'ഇപ്പോൾ നടീൽ സമയമാണ്. മണ്ണിന്റെ $source പി എച്ച് $ph ഈ വിളയ്ക്ക് ചേരും.'
            : 'The planting window is open. The $source soil pH of $ph is in range.',
      if (forecast == 7)
        ml
            ? 'അടുത്ത ഏഴു ദിവസത്തെ താപനിലയും ചേരുന്നു.'
            : 'All seven forecast days are in the temperature range.',
      if (preferredSoil)
        ml ? 'ഈ മണ്ണിനവും യോജിക്കും.' : 'Your soil type is a preferred match.',
      ml
          ? 'വിളവെടുക്കാൻ സാധാരണ $days ദിവസം വേണം.'
          : 'Typical time to harvest is about $days days.',
    ].join(' ');
  }
}
