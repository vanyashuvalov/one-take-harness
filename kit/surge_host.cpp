// SPDX-License-Identifier: GPL-3.0-or-later
// Local offline host for the TaktSurge ABI. One synth instance per performance
// keeps overlapping voices, sequencers and internal effect tails alive.
#include "TaktSurge.h"
#include <cstdlib>
#include <algorithm>
#include <array>
#include <fstream>
#include <iostream>
#include <memory>
#include <vector>

int main(int argc,char** argv) {
    if(argc!=4 && argc!=5) return 2;
    const double shift = argc==5 ? std::atof(argv[4])/100.0 : 0.;
    std::ifstream patch(argv[2],std::ios::binary);
    std::vector<uint8_t> data((std::istreambuf_iterator<char>(patch)),{});
    double bpm,rate;
    int length,voices;
    if(!(std::cin>>bpm>>rate>>length>>voices) || length<1 || bpm<=0) return 3;
    std::unique_ptr<TSSynth,decltype(&ts_destroy)> synth(
        ts_create(argv[1],data.data(),int(data.size()),rate,voices),ts_destroy);
    auto* s=synth.get();
    if(!s) return 4;
    for(int i=0;i<8;i++) {
        double v;
        if(!(std::cin>>v)) return 5;
        if(v>=0) ts_macro(s,i,v);
    }
    std::ofstream out(argv[3],std::ios::binary);
    int position=0;
    auto render=[&](int end){
        std::array<float,256> left,right;
        std::array<float,512> both;
        while(position<end) {
            int n=std::min(256,end-position);
            ts_time(s,bpm,position*bpm/(60*rate));
            ts_render(s,left.data(),right.data(),n);
            for(int i=0;i<n;i++) { both[i*2]=left[i]; both[i*2+1]=right[i]; }
            out.write(reinterpret_cast<const char*>(both.data()),2*n*sizeof(float));
            position+=n;
        }
    };
    int frame,id,key;
    double velocity;
    while(std::cin>>frame>>id>>key>>velocity) {
        if(frame<position || frame>length || key<0 || key>127) return 6;
        render(frame);
        if(velocity>0) {
            ts_note_on(s,id,key,velocity);
            // Correct pitch on the active voice without resampling the output bus.
            if(shift!=0.) ts_expression(s,id,key,shift,1.);
        }
        else ts_note_off(s,id,key);
    }
    render(length);
    out.close();
    return out ? 0 : 7;
}
