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
    final bloc = CampusBloc(repo);
    final ready = bloc.stream.firstWhere((s) => s.data != null);
    bloc.add(const ScenarioChanged(fee: 600, demand: 50));
    bloc.add(const RankingsRequested());
    await ready;
    expect(bloc.state.data, isNotNull);
    final changed = bloc.stream.firstWhere((s) => s.demand == 0);
    bloc.add(const ScenarioChanged(demand: 0, readiness: 0, affordability: 0));
    await changed;
    expect(bloc.state.data, isNull);
    bloc.add(const RankingsRequested());
    await bloc.close();
    expect(calls, 1);
    repo.close();
  });
}
