import "package:flutter/material.dart";
import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ithute_market_research/features/school/school_page.dart';

void main() {
  testWidgets('mobile school requires a selection and clears the previous family', (tester) async {
    tester.view.physicalSize = const Size(320, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final client = MockClient((r) async {
      if (r.url.path.endsWith('/mine')) {
        return http.Response(jsonEncode([for (final id in ['Alpha', 'Beta'])
          {'school_id':id, 'school':{'name':id}}]), 200);
      }
      if (r.url.path.endsWith('/activate')) return http.Response('{}', 200);
      final id = r.headers['X-School-ID'];
      return http.Response(jsonEncode({'portal':'parent','children':[
        {'name':'Learner $id', 'currency':'LSL', 'fee_balance':'20.00'}
      ]}), 200);
    });
    await tester.pumpWidget(SchoolApp(client: client));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Select school'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Alpha').last);
    await tester.pumpAndSettle();
    expect(find.text('Learner Alpha'), findsOneWidget);
    await tester.tap(find.text('Alpha').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Beta').last);
    await tester.pumpAndSettle();
    expect(find.text('Learner Alpha'), findsNothing);
    expect(find.text('Learner Beta'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
