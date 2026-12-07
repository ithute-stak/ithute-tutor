import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'research_bloc.dart';

class CampusState {
  const CampusState({this.demand=30,this.readiness=25,this.affordability=20,this.fee=400,this.data,this.loading=false,this.error=false});
  final int demand,readiness,affordability,fee;
  final Map<String,dynamic>? data;
  final bool loading,error;
}
class CampusCubit extends Cubit<CampusState> {
  CampusCubit(this.repo):super(const CampusState());
  final ResearchRepository repo;
  void change({int? demand,int? readiness,int? affordability,int? fee}){
    if(state.loading)return;
    emit(CampusState(demand:demand??state.demand,readiness:readiness??state.readiness,affordability:affordability??state.affordability,fee:fee??state.fee));
  }
  Future<void> calculate() async {
    final s=state;
    if(s.loading||s.demand+s.readiness+s.affordability==0)return;
    emit(CampusState(demand:s.demand,readiness:s.readiness,affordability:s.affordability,fee:s.fee,loading:true));
    try {
      final data=await repo.get('recommendations?demand=${s.demand}&readiness=${s.readiness}&affordability=${s.affordability}&fee=${s.fee}');
      if(!isClosed)emit(CampusState(demand:s.demand,readiness:s.readiness,affordability:s.affordability,fee:s.fee,data:data));
    } catch (_) {
      if(!isClosed)emit(CampusState(demand:s.demand,readiness:s.readiness,affordability:s.affordability,fee:s.fee,error:true));
    }
  }
}
class CampusRanking extends StatelessWidget {
  const CampusRanking({super.key});
  @override
  Widget build(BuildContext context)=>BlocProvider(create:(context)=>CampusCubit(context.read<ResearchRepository>()),child:BlocBuilder<CampusCubit,CampusState>(builder:(context,s){
    final cubit=context.read<CampusCubit>();
    final data=s.data;
    Widget weight(String label,int value,ValueChanged<int> change)=>Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
      Text('$label · $value points'),
      Slider(value:value.toDouble(),min:0,max:100,divisions:20,onChanged:s.loading?null:(v)=>change(v.round())),
    ]);
    return Card(child: Padding(padding:const EdgeInsets.all(20),child:Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[
      const Text('Campus decision lab',style:TextStyle(fontSize:24,fontWeight:FontWeight.bold)),
      const Text('Compare campus demand using actual survey responses. Rankings are provisional; transport and operating costs are not yet measured.'),
      const SizedBox(height:12),
      weight('Demand',s.demand,(v)=>cubit.change(demand:v)),
      weight('Enrolment readiness',s.readiness,(v)=>cubit.change(readiness:v)),
      weight('Tuition affordability',s.affordability,(v)=>cubit.change(affordability:v)),
      DropdownButtonFormField<int>(initialValue:s.fee,decoration:const InputDecoration(labelText:'Proposed monthly tuition'),items:[for(final fee in [200,400,600,1000]) DropdownMenuItem(value:fee,child:Text('M$fee'))],onChanged:s.loading?null:(v)=>cubit.change(fee:v)),
      const SizedBox(height:12),
      FilledButton(onPressed:s.loading||s.demand+s.readiness+s.affordability==0?null:cubit.calculate,child:Text(s.loading?'Calculating…':'Calculate campus rankings')),
      if(s.error)const Text('Unable to calculate. Please retry.'),
      if(s.loading)const LinearProgressIndicator(),
      if(data!=null)...[
        const SizedBox(height:16),
        Text((data['shortlist'] as List).isEmpty?'Insufficient evidence for a shortlist':'Provisional shortlist: ${(data['shortlist'] as List).join(', ')}',style:const TextStyle(fontSize:18,fontWeight:FontWeight.bold)),
        Text('${data['physical_responses']} named campus responses · minimum ${data['minimum_sample']} per campus'),
        const Text('Affordability counts only budgets whose lower bound meets the fee. Unknown budgets are not counted as affordable.'),
        for(final item in (data['ranking'] as List)) if(item['responses']!=0)
          Padding(padding:const EdgeInsets.symmetric(vertical:8),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
            Text("${item['campus']} · ${item['score']}/100",style:const TextStyle(fontWeight:FontWeight.bold)),
            TweenAnimationBuilder<double>(tween:Tween(begin:0,end:(item['score'] as num).toDouble()/100),duration:const Duration(milliseconds:450),builder:(context,value,_)=>LinearProgressIndicator(value:value)),
            Text("${item['responses']} responses · ${item['ready']} ready · ${item['affordable']} affordable · ${item['sample_sufficient']==true?'Sample threshold met':'Small sample'}"),
          ])),
        const SizedBox(height:12),
        const Text('District reach',style:TextStyle(fontWeight:FontWeight.bold)),
        for(final entry in (data['districts'] as Map).entries) Text('${entry.key}: ${entry.value}'),
      ],
    ])));
  }));
}
