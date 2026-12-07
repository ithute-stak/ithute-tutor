import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ithute_market_research/district_heatmap.dart';

void main(){
  testWidgets('district heatmap includes all ten and selects actual counts', (tester) async {
    await tester.pumpWidget(const MaterialApp(home:Scaffold(body:SingleChildScrollView(child:DistrictHeatmap(counts:{'Maseru':10,'Leribe':30})))));
    expect(find.text('Botha-Bothe'),findsOneWidget);
    expect(find.text('40 survey responses · select a district to explore'),findsOneWidget);
    await tester.tap(find.text('Leribe'));
    await tester.pumpAndSettle();
    expect(find.text('Leribe: 30 responses · 75.0% of surveyed demand'),findsOneWidget);
  });
}
