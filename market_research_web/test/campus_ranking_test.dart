import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:ithute_market_research/campus_ranking.dart';
import 'package:ithute_market_research/research_bloc.dart';

void main() {
  test('adjustable fee and weights are sent and stale results cleared', () async {
    var calls = 0;
    final repo = ResearchRepository(client: MockClient((r) async {
      calls++;
      expect(r.url.queryParameters['fee'], '600');
      expect(r.url.queryParameters['demand'], '50');
      return http.Response('{"ranking":[],"shortlist":[]}', 200);
    }));
    final cubit = CampusCubit(repo);
    cubit.change(fee: 600, demand:50);
    await cubit.calculate();
    expect(cubit.state.data, isNotNull);
    cubit.change(demand:0, readiness:0, affordability:0);
    expect(cubit.state.data,isNull);
    await cubit.calculate();
    expect(calls,1);
    await cubit.close();
    repo.close();
  });
}
