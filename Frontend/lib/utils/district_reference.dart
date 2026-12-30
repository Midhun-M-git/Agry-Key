// Kerala DES EARAS https://www.ecostat.kerala.gov.in/dataset/28
// Edition 2025-08-18, CSV SHA256 60212cac72a7fe29de79a3cfc196e986d73f165db7d75e6dc0f134be7183e5b1.
// Latest reconciled observations from scripts/import_earas.py since 2021-22.
// Each tuple is (agricultural year, tonnes per hectare), never a yield forecast.
const _annual = <String, Map<String, (String, double)>>{
  'Thiruvananthapuram': {
    'Paddy (Dhan) Common': ('2022-23', 2.495),
    'Cassava / Tapioca': ('2023-24', 33.292),
    'Banana': ('2023-24', 7.848),
  },
  'Kollam': {
    'Paddy (Dhan) Common': ('2022-23', 2.374),
    'Cassava / Tapioca': ('2023-24', 39.3),
    'Banana': ('2023-24', 7.601),
  },
  'Pathanamthitta': {
    'Paddy (Dhan) Common': ('2022-23', 3.306),
    'Cassava / Tapioca': ('2023-24', 50.49),
    'Banana': ('2023-24', 7.674),
  },
  'Alappuzha': {
    'Paddy (Dhan) Common': ('2022-23', 3.087),
    'Cassava / Tapioca': ('2023-24', 35.6),
    'Banana': ('2023-24', 8.39),
  },
  'Kottayam': {
    'Paddy (Dhan) Common': ('2022-23', 3.066),
    'Cassava / Tapioca': ('2023-24', 52.307),
    'Banana': ('2023-24', 9.696),
  },
  'Idukki': {
    'Paddy (Dhan) Common': ('2022-23', 2.547),
    'Cassava / Tapioca': ('2023-24', 52.999),
    'Banana': ('2023-24', 11.836),
  },
  'Ernakulam': {
    'Paddy (Dhan) Common': ('2022-23', 2.453),
    'Cassava / Tapioca': ('2023-24', 48.387),
    'Banana': ('2023-24', 9.696),
  },
  'Thrissur': {
    'Paddy (Dhan) Common': ('2022-23', 3.426),
    'Cassava / Tapioca': ('2023-24', 45.175),
    'Banana': ('2023-24', 10.561),
  },
  'Palakkad': {
    'Paddy (Dhan) Common': ('2022-23', 3.189),
    'Cassava / Tapioca': ('2023-24', 39.669),
    'Banana': ('2023-24', 11.565),
  },
  'Malappuram': {
    'Paddy (Dhan) Common': ('2022-23', 3.502),
    'Cassava / Tapioca': ('2023-24', 40.948),
    'Banana': ('2023-24', 10.081),
  },
  'Kozhikode': {
    'Paddy (Dhan) Common': ('2022-23', 1.392),
    'Cassava / Tapioca': ('2023-24', 34.692),
    'Banana': ('2023-24', 10.895),
  },
  'Wayanad': {
    'Paddy (Dhan) Common': ('2022-23', 2.831),
    'Cassava / Tapioca': ('2023-24', 45.193),
    'Banana': ('2023-24', 9.926),
  },
  'Kannur': {
    'Paddy (Dhan) Common': ('2022-23', 2.216),
    'Cassava / Tapioca': ('2023-24', 43.329),
    'Banana': ('2023-24', 10.061),
  },
  'Kasaragod': {
    'Paddy (Dhan) Common': ('2022-23', 2.249),
    'Cassava / Tapioca': ('2023-24', 34.432),
    'Banana': ('2023-24', 10.911),
  },
};

(String, double)? referenceYield(String district, String crop) =>
    _annual[district]?[crop];

final _history = {
  for (final district in _annual.entries)
    district.key: {
      for (final row in district.value.entries)
        row.key: {
          'source':
              'Kerala DES EARAS https://www.ecostat.kerala.gov.in/dataset/28',
          'unit': 't/ha',
          'region': district.key,
          'missing_status': 'AVAILABLE',
          'applicable_season': row.value.$1,
          'value': row.value.$2,
        }
    }
};

void addDistrictReference(
    Map<String, dynamic> planning, String district, int? plotId) {
  if (plotId == null ||
      planning['calendar_only'] != true ||
      planning['plot_state'] != 'Kerala' ||
      !_history.containsKey(district) ||
      planning['district_yield_history'] != null) {
    return;
  }
  planning['district_yield_history'] = _history[district];
  planning['historical_preview'] = true;
}
