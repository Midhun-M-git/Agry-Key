// District aggregates only. Never substitute survey ranges for measured pH.
// https://www.keralasoilfertility.net/en/fertility_status_kerala.jsp (district soil reaction)
// https://ecostat.kerala.gov.in/storage/publications/1949.pdf#page=288 (Table 13, net irrigated ha)
const districtEvidence = {
  'thiruvananthapuram': (share: 74, low: 5.1, high: 6.5, netHa: 6973.907),
  'kollam': (share: 68, low: 5.1, high: 6.5, netHa: 5103.525),
  'pathanamthitta': (share: 58, low: 4.5, high: 5.5, netHa: 6193.128),
  'alappuzha': (share: 70, low: 3.5, high: 6.0, netHa: 33735.039),
  'kottayam': (share: 70, low: 4.5, high: 6.0, netHa: 19028.977),
  'idukki': (share: 74, low: 4.5, high: 5.5, netHa: 68164.427),
  'ernakulam': (share: 62, low: 5.1, high: 6.5, netHa: 26129.025),
  'thrissur': (share: 66, low: 4.5, high: 6.0, netHa: 68021.93),
  'palakkad': (share: 74, low: 4.5, high: 6.0, netHa: 81174.224),
  'malappuram': (share: 70, low: 5.1, high: 6.5, netHa: 31202.422),
  'kozhikode': (share: 71, low: 4.5, high: 6.0, netHa: 4632.205),
  'wayanad': (share: 61, low: 3.5, high: 5.0, netHa: 16574.207),
  'kannur': (share: 75, low: 4.5, high: 6.0, netHa: 13027.595),
  'kasaragod': (share: 76, low: 4.5, high: 6.0, netHa: 58316.91),
};

String surveyNote(String state, String district, bool ml) {
  final row = districtEvidence[district.trim().toLowerCase()];
  if (state.trim().toLowerCase() != 'kerala' || row == null) return '';
  final area = row.netHa.round();
  return ml
      ? '$district ജില്ലയിൽ മണ്ണ് സർവേയിൽ ${row.share}% സാമ്പിളുകളുടെ പി എച്ച് ${row.low} മുതൽ ${row.high} വരെ. 2024–25ൽ ജില്ലയിൽ $area ഹെക്ടറിൽ ജലസേചനം ഉണ്ടായിരുന്നു. ഇത് ഈ സ്ഥലത്തെ പരിശോധനയല്ല.'
      : 'In $district, ${row.share}% of surveyed soils had pH ${row.low} to ${row.high}. Net irrigated area was $area hectares in 2024–25. Neither tells us the pH or water supply of this plot.';
}

bool? confirmedWater(Map? record, DateTime now) {
  final day = DateTime.tryParse('${record?['at']}');
  if (day == null || day.isAfter(now) || now.difference(day).inDays >= 30) {
    return null;
  }
  final value = record?['water'];
  return value is bool ? value : null;
}
