import 'features/dashboard/dashboard_bloc.dart';
import 'features/dashboard/section_refresh.dart';
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'research_bloc.dart';

class CampusState {
  const CampusState(
      {this.demand = 30,
      this.readiness = 25,
      this.affordability = 20,
      this.fee = 400,
      this.data,
      this.loading = false,
      this.error = false});
  final int demand, readiness, affordability, fee;
  final Map<String, dynamic>? data;
  final bool loading, error;
}

sealed class CampusEvent {
  const CampusEvent();
}

class ScenarioChanged extends CampusEvent {
  const ScenarioChanged({this.demand, this.readiness, this.affordability, this.fee});
  final int? demand, readiness, affordability, fee;
}

class RankingsRequested extends CampusEvent {
  const RankingsRequested();
}

class CampusBloc extends Bloc<CampusEvent, CampusState> {
  CampusBloc(this.repo) : super(const CampusState()) {
    on<ScenarioChanged>((e, emit) {
      if (state.loading) return;
      emit(CampusState(
          demand: e.demand ?? state.demand,
          readiness: e.readiness ?? state.readiness,
          affordability: e.affordability ?? state.affordability,
          fee: e.fee ?? state.fee));
    });
    on<RankingsRequested>(_calculate);
  }
  final ResearchRepository repo;
  Future<void> _calculate(RankingsRequested event, Emitter<CampusState> emit) async {
    final s = state;
    if (s.loading || s.demand + s.readiness + s.affordability == 0) return;
    emit(CampusState(
        demand: s.demand,
        readiness: s.readiness,
        affordability: s.affordability,
        fee: s.fee,
        loading: true));
    try {
      final data = await repo.get(
          'recommendations?demand=${s.demand}&readiness=${s.readiness}&affordability=${s.affordability}&fee=${s.fee}');
      if (!emit.isDone)
        emit(CampusState(
            demand: s.demand,
            readiness: s.readiness,
            affordability: s.affordability,
            fee: s.fee,
            data: data));
    } catch (_) {
      if (!emit.isDone)
        emit(CampusState(
            demand: s.demand,
            readiness: s.readiness,
            affordability: s.affordability,
            fee: s.fee,
            error: true));
    }
  }
}

class CampusRanking extends StatelessWidget {
  const CampusRanking({super.key});
  @override
  Widget build(BuildContext context) => BlocProvider(
      create: (context) => CampusBloc(context.read<ResearchRepository>()),
      child: BlocBuilder<CampusBloc, CampusState>(builder: (context, s) {
        final bloc = context.read<CampusBloc>();
        final data = s.data;
        Widget weight(String label, int value, ValueChanged<int> change) =>
            Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('$label · $value points'),
              Slider(
                  value: value.toDouble(),
                  min: 0,
                  max: 100,
                  divisions: 20,
                  onChanged: s.loading ? null : (v) => change(v.round())),
            ]);
        return SectionRefresh(
            section: Section.campus,
            onRefresh: () => bloc.add(const RankingsRequested()),
            child: Card(
                child: Padding(
                    padding: const EdgeInsets.all(20),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                      const Text('Campus decision lab',
                          style: TextStyle(fontSize: 24, fontWeight: FontWeight.bold)),
                      const Text(
                          'Compare campus demand using actual survey responses. Rankings are provisional; transport and operating costs are not yet measured.'),
                      const SizedBox(height: 12),
                      weight('Demand', s.demand, (v) => bloc.add(ScenarioChanged(demand: v))),
                      weight('Enrolment readiness', s.readiness,
                          (v) => bloc.add(ScenarioChanged(readiness: v))),
                      weight('Tuition affordability', s.affordability,
                          (v) => bloc.add(ScenarioChanged(affordability: v))),
                      DropdownButtonFormField<int>(
                          initialValue: s.fee,
                          decoration:
                              const InputDecoration(labelText: 'Proposed monthly tuition'),
                          items: [
                            for (final fee in [200, 400, 600, 1000])
                              DropdownMenuItem(value: fee, child: Text('M$fee'))
                          ],
                          onChanged: s.loading ? null : (v) => bloc.add(ScenarioChanged(fee: v))),
                      const SizedBox(height: 12),
                      FilledButton(
                          onPressed: s.loading || s.demand + s.readiness + s.affordability == 0
                              ? null
                              : () => bloc.add(const RankingsRequested()),
                          child: Text(s.loading ? 'Calculating…' : 'Calculate campus rankings')),
                      if (s.error) const Text('Unable to calculate. Please retry.'),
                      if (s.loading) const LinearProgressIndicator(),
                      if (data != null) ...[
                        const SizedBox(height: 16),
                        Text(
                            (data['shortlist'] as List).isEmpty
                                ? 'Insufficient evidence for a shortlist'
                                : 'Provisional shortlist: ${(data['shortlist'] as List).join(', ')}',
                            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
                        Text(
                            '${data['physical_responses']} named campus responses · minimum ${data['minimum_sample']} per campus'),
                        const Text(
                            'Affordability counts only budgets whose lower bound meets the fee. Unknown budgets are not counted as affordable.'),
                        for (final item in (data['ranking'] as List))
                          if (item['responses'] != 0)
                            Padding(
                                padding: const EdgeInsets.symmetric(vertical: 8),
                                child: Column(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Text("${item['campus']} · ${item['score']}/100",
                                          style: const TextStyle(fontWeight: FontWeight.bold)),
                                      TweenAnimationBuilder<double>(
                                          tween: Tween(
                                              begin: 0,
                                              end: (item['score'] as num).toDouble() / 100),
                                          duration: const Duration(milliseconds: 450),
                                          builder: (context, value, _) =>
                                              LinearProgressIndicator(value: value)),
                                      Text(
                                          "${item['responses']} responses · ${item['ready']} ready · ${item['affordable']} affordable · ${item['sample_sufficient'] == true ? 'Sample threshold met' : 'Small sample'}"),
                                    ])),
                        const SizedBox(height: 12),
                        const Text('District reach',
                            style: TextStyle(fontWeight: FontWeight.bold)),
                        for (final entry in (data['districts'] as Map).entries)
                          Text('${entry.key}: ${entry.value}'),
                      ],
                    ]))));
      }));
}
