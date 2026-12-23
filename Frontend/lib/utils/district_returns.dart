// Kerala DES, Report on Cost of Cultivation 2023–24, Palakkad.
// https://ecostat.kerala.gov.in/storage/publications/1905.pdf
// SHA256 e27af963d7f78ba717e1cbad5416db84b56f8ece46d1c042cdb8fb8084df3a87
// PDF pages (not printed numbers). A4 total including by-products less
// A2 row 17 Cost C, both INR/ha. Definitions pp. 20–22. Never annualize.
// Winter tomato has output but only Idukki cost on p.250. No imputation.
class DistrictReturn {
  final String id, en, ml;
  final int costPage, outputPage, output, cost;
  final int? season; // A4 columns 0 autumn, 1 winter, 2 summer
  const DistrictReturn(this.id, this.en, this.ml, this.costPage,
      this.outputPage, this.output, this.cost,
      [this.season]);
  int net(num acres) => ((output - cost) * acres * 0.40468564224).round();
  String name(bool local) {
    final label = local ? ml : en;
    if (season == null) return label;
    final seasons = local
        ? const ['ശരത്‌കാലം', 'ശീതകാലം', 'വേനൽ']
        : const ['Autumn', 'Winter', 'Summer'];
    return '$label · ${seasons[season!]}';
  }
}

num? palakkadArea(Map status) {
  final data = status['telemetry'];
  final acres = data is Map ? data['area_acres'] : null;
  if (status['plot_state'] != 'Kerala' ||
      status['plot_district'] != 'Palakkad' ||
      status['plot_id'] == null ||
      status['cache_expired'] == true ||
      acres is! num ||
      !acres.isFinite ||
      acres <= 0) {
    return null;
  }
  return acres;
}

// KAU Package of Practices 2016 pp. 194–199 (PDF) and p.231.
// https://extension.kau.in/sites/default/files/documents/pop2016.pdf
// General windows only. Do not infer a DES survey season from a sowing date.
bool inKeralaWindow(String id, int month) => switch (id) {
      'bitter_gourd' ||
      'snake_gourd' ||
      'ash_gourd' ||
      'cucumber' =>
        const [1, 2, 3, 9, 10, 11, 12].contains(month),
      'pineapple' => month == 5 || month == 6,
      _ => false,
    };

const palakkadReturns = [
  DistrictReturn('paddy', 'Paddy', 'നെല്ല്', 211, 269, 155441, 229035, 0),
  DistrictReturn('paddy', 'Paddy', 'നെല്ല്', 213, 270, 165009, 218893, 1),
  DistrictReturn('paddy', 'Paddy', 'നെല്ല്', 215, 270, 172609, 227133, 2),
  DistrictReturn('banana', 'Banana', 'വാഴ', 222, 272, 574951, 536501),
  DistrictReturn(
      'pineapple', 'Pineapple', 'കൈതച്ചക്ക', 227, 273, 682818, 545613),
  DistrictReturn('tapioca', 'Tapioca', 'കപ്പ', 221, 272, 719867, 437749),
  DistrictReturn(
      'bitter_gourd', 'Bitter gourd', 'പാവൽ', 228, 274, 619029, 325026, 0),
  DistrictReturn(
      'bitter_gourd', 'Bitter gourd', 'പാവൽ', 230, 274, 555624, 307977, 1),
  DistrictReturn(
      'bitter_gourd', 'Bitter gourd', 'പാവൽ', 231, 274, 279933, 355647, 2),
  DistrictReturn(
      'snake_gourd', 'Snake gourd', 'പടവലം', 242, 276, 431137, 314771, 0),
  DistrictReturn(
      'snake_gourd', 'Snake gourd', 'പടവലം', 243, 276, 331230, 309561, 1),
  DistrictReturn(
      'snake_gourd', 'Snake gourd', 'പടവലം', 244, 276, 169480, 358420, 2),
  DistrictReturn(
      'ash_gourd', 'Ash gourd', 'കുമ്പളം', 236, 275, 287267, 450318, 0),
  DistrictReturn(
      'ash_gourd', 'Ash gourd', 'കുമ്പളം', 237, 275, 280845, 257630, 1),
  DistrictReturn(
      'ash_gourd', 'Ash gourd', 'കുമ്പളം', 238, 275, 217360, 336365, 2),
  DistrictReturn(
      'cucumber', 'Cucumber', 'വെള്ളരി', 239, 275, 158554, 851886, 0),
  DistrictReturn(
      'cucumber', 'Cucumber', 'വെള്ളരി', 240, 275, 198776, 302773, 1),
  DistrictReturn(
      'cucumber', 'Cucumber', 'വെള്ളരി', 241, 275, 109250, 281636, 2),
  DistrictReturn('cowpea', 'Cowpea', 'പയർ', 232, 274, 486343, 452991, 0),
  DistrictReturn('cowpea', 'Cowpea', 'പയർ', 233, 274, 417065, 342053, 1),
  DistrictReturn('cowpea', 'Cowpea', 'പയർ', 234, 274, 117688, 339969, 2),
  DistrictReturn('okra', 'Okra', 'വെണ്ട', 245, 276, 232050, 442561, 0),
  DistrictReturn('okra', 'Okra', 'വെണ്ട', 246, 276, 263130, 308151, 1),
  DistrictReturn('okra', 'Okra', 'വെണ്ട', 247, 276, 241919, 352882, 2),
  DistrictReturn('tomato', 'Tomato', 'തക്കാളി', 249, 277, 313659, 404784, 0),
  DistrictReturn('tomato', 'Tomato', 'തക്കാളി', 251, 277, 278575, 506236, 2),
  DistrictReturn('ginger', 'Ginger', 'ഇഞ്ചി', 224, 273, 1494125, 429758),
  DistrictReturn('turmeric', 'Turmeric', 'മഞ്ഞൾ', 225, 273, 391177, 351879),
  DistrictReturn(
      'pepper', 'Black pepper', 'കുരുമുളക്', 223, 273, 303298, 646691),
  DistrictReturn('cardamom', 'Cardamom', 'ഏലം', 235, 275, 746701, 449844),
  DistrictReturn('coconut', 'Coconut', 'തെങ്ങ്', 217, 271, 157833, 455497),
  DistrictReturn('arecanut', 'Arecanut', 'കവുങ്ങ്', 219, 271, 498027, 644445),
];
