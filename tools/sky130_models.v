// Minimal behavioral models for the sky130_fd_sc_hd cells used in the
// warmup design. Signal pins only (netlists here carry no power pins).

module sky130_fd_sc_hd__dfrtp_2 (input CLK, D, RESET_B, output reg Q);
  always @(posedge CLK or negedge RESET_B)
    if (!RESET_B) Q <= 1'b0; else Q <= D;
endmodule

module sky130_fd_sc_hd__mux2_1 (input A0, A1, S, output X);
  assign X = S ? A1 : A0;
endmodule

module sky130_fd_sc_hd__clkbuf_16 (input A, output X);
  assign X = A;
endmodule

module sky130_fd_sc_hd__and2_2 (input A, B, output X);
  assign X = A & B;
endmodule

module sky130_fd_sc_hd__and3_2 (input A, B, C, output X);
  assign X = A & B & C;
endmodule

module sky130_fd_sc_hd__and4bb_2 (input A_N, B_N, C, D, output X);
  assign X = ~A_N & ~B_N & C & D;
endmodule

module sky130_fd_sc_hd__or2_2 (input A, B, output X);
  assign X = A | B;
endmodule

module sky130_fd_sc_hd__nand2_2 (input A, B, output Y);
  assign Y = ~(A & B);
endmodule

module sky130_fd_sc_hd__nor2_2 (input A, B, output Y);
  assign Y = ~(A | B);
endmodule

module sky130_fd_sc_hd__xor2_2 (input A, B, output X);
  assign X = A ^ B;
endmodule

module sky130_fd_sc_hd__xnor2_2 (input A, B, output Y);
  assign Y = ~(A ^ B);
endmodule

module sky130_fd_sc_hd__a21o_2 (input A1, A2, B1, output X);
  assign X = (A1 & A2) | B1;
endmodule

module sky130_fd_sc_hd__a21bo_2 (input A1, A2, B1_N, output X);
  assign X = (A1 & A2) | ~B1_N;
endmodule

module sky130_fd_sc_hd__a21boi_2 (input A1, A2, B1_N, output Y);
  assign Y = ~((A1 & A2) | ~B1_N);
endmodule

module sky130_fd_sc_hd__a31o_2 (input A1, A2, A3, B1, output X);
  assign X = (A1 & A2 & A3) | B1;
endmodule

module sky130_fd_sc_hd__o21bai_2 (input A1, A2, B1_N, output Y);
  assign Y = ~((A1 | A2) & ~B1_N);
endmodule

// Physical-only cells: no logic.
module sky130_fd_sc_hd__tapvpwrvgnd_1 ();
endmodule

module sky130_fd_sc_hd__decap_3 ();
endmodule
